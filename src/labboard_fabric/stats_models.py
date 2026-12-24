"""Pure-NumPy / stdlib statistical modeling, curve fitting, inference, survival, and PCA.

All distribution tail probabilities and critical values are computed directly from stdlib
``math`` (regularized incomplete beta & gamma continued fractions) and ``numpy``, keeping
runtime dependencies strictly lean (``pydantic``, ``numpy``, ``openpyxl`` only). Every returned
payload is strictly JSON-safe (no ``NaN`` or ``Infinity`` values).
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any

import numpy as np

from labboard_fabric.visibility_engine import downsample_indices

_FPMIN = 1e-300
_CF_EPS = 1e-14
_CF_MAXIT = 300
_RIGHT_CENSOR_PREFIX_RE = re.compile(r"^\s*(?:>=|>)\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*$")
_RIGHT_CENSOR_PLUS_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*\+\s*$")
_LEFT_CENSOR_RE = re.compile(r"^\s*(?:<=|<|nd\b|blq\b|bdl\b|lod\b|lloq\b)", re.IGNORECASE)


def _clean(value: float | None, ndigits: int = 6) -> float | None:
    if value is None:
        return None
    fval = float(value)
    if not math.isfinite(fval):
        return None
    return round(fval, ndigits)


def _clean_list(arr: np.ndarray, ndigits: int = 6) -> list[float | None]:
    return [_clean(float(v), ndigits) for v in arr]


# --------------------------------------------------------------------------- special functions


def _betacf(a: float, b: float, x: float) -> float:
    """Modified Lentz continued fraction for the regularized incomplete beta function."""
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < _FPMIN:
        d = _FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, _CF_MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1.0 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1.0 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _CF_EPS:
            break
    return h


def betainc_reg(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b) for a > 0, b > 0, x in [0, 1]."""
    if a <= 0.0 or b <= 0.0 or math.isnan(x):
        return math.nan
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(log_bt) if log_bt > -745.0 else 0.0
    if x < (a + 1.0) / (a + b + 2.0):
        val = bt * _betacf(a, b, x) / a
    else:
        val = 1.0 - bt * _betacf(b, a, 1.0 - x) / b
    return max(0.0, min(1.0, val))


def gammaincc_reg(a: float, x: float) -> float:
    """Regularized upper incomplete gamma function Q(a, x) for a > 0, x >= 0."""
    if a <= 0.0 or math.isnan(x):
        return math.nan
    if x <= 0.0:
        return 1.0
    log_gln = math.lgamma(a)
    if x < a + 1.0:
        # Series representation for lower incomplete gamma P(a, x), then Q = 1 - P.
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(_CF_MAXIT):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) <= abs(total) * _CF_EPS:
                break
        log_pref = -x + a * math.log(x) - log_gln
        p_val = total * (math.exp(log_pref) if log_pref > -745.0 else 0.0)
        return max(0.0, min(1.0, 1.0 - p_val))
    # Lentz continued fraction for upper incomplete gamma Q(a, x).
    b = x + 1.0 - a
    c = 1.0 / _FPMIN
    d = 1.0 / b if abs(b) >= _FPMIN else 1.0 / _FPMIN
    h = d
    for i in range(1, _CF_MAXIT + 1):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = b + an / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _CF_EPS:
            break
    log_pref = -x + a * math.log(x) - log_gln
    q_val = h * (math.exp(log_pref) if log_pref > -745.0 else 0.0)
    return max(0.0, min(1.0, q_val))


def norm_sf_two_sided(abs_z: float) -> float:
    """Two-sided standard normal p-value P(|Z| >= |z|)."""
    if not math.isfinite(abs_z):
        return 0.0 if abs_z == math.inf or abs_z == -math.inf else math.nan
    return max(0.0, min(1.0, math.erfc(abs(abs_z) / math.sqrt(2.0))))


def t_sf_two_sided(abs_t: float, df: float) -> float:
    """Two-sided Student-t p-value P(|T_df| >= |t|)."""
    if df <= 0.0 or math.isnan(abs_t):
        return math.nan
    if math.isinf(abs_t):
        return 0.0
    if abs_t == 0.0:
        return 1.0
    t2 = abs_t * abs_t
    x = df / (df + t2)
    return betainc_reg(0.5 * df, 0.5, x)


def t_crit_two_sided(df: float, alpha: float = 0.05) -> float:
    """Exact two-sided Student-t critical value t_{1 - alpha/2, df}."""
    if df <= 0.0 or not (0.0 < alpha < 1.0):
        return math.nan
    lo = 0.0
    hi = 2.0
    while t_sf_two_sided(hi, df) > alpha and hi < 1e9:
        hi *= 2.0
    for _ in range(64):
        mid = 0.5 * (lo + hi)
        if t_sf_two_sided(mid, df) > alpha:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-11 * max(1.0, hi):
            break
    return 0.5 * (lo + hi)


def f_sf(f_val: float, df1: float, df2: float) -> float:
    """Upper-tail Fisher-F p-value P(F_{df1, df2} >= f_val)."""
    if df1 <= 0.0 or df2 <= 0.0 or math.isnan(f_val):
        return math.nan
    if f_val <= 0.0:
        return 1.0
    if math.isinf(f_val):
        return 0.0
    x = df2 / (df2 + df1 * f_val)
    return betainc_reg(0.5 * df2, 0.5 * df1, x)


def chi2_sf(x: float, df: float) -> float:
    """Upper-tail chi-square p-value P(X^2_df >= x)."""
    if df <= 0.0 or math.isnan(x):
        return math.nan
    if x <= 0.0:
        return 1.0
    if math.isinf(x):
        return 0.0
    return gammaincc_reg(0.5 * df, 0.5 * x)


# --------------------------------------------------------------------------- ranks & information


def _average_ranks_1d(arr: np.ndarray) -> tuple[np.ndarray, float]:
    """Return (1-based average ranks, tie_correction_sum = sum(t^3 - t))."""
    n = arr.size
    if n == 0:
        return np.empty(0, dtype=np.float64), 0.0
    order = np.argsort(arr, kind="mergesort")
    sorted_v = arr[order]
    ranks_s = np.empty(n, dtype=np.float64)
    tie_sum = 0.0
    i = 0
    while i < n:
        j = i + 1
        while j < n and sorted_v[j] == sorted_v[i]:
            j += 1
        t = j - i
        if t > 1:
            tie_sum += float(t * t * t - t)
        ranks_s[i:j] = 0.5 * (i + j - 1) + 1.0
        i = j
    out = np.empty(n, dtype=np.float64)
    out[order] = ranks_s
    return out, tie_sum


def _aic_bic(n: int, rss: float, k_params: int) -> tuple[float | None, float | None]:
    """Gaussian-likelihood AIC and BIC (k_params includes curve params + sigma)."""
    if n <= k_params:
        return None, None
    sigma2 = max(rss / float(n), 1e-300)
    log_term = n * math.log(sigma2)
    aic = log_term + 2.0 * k_params
    bic = log_term + k_params * math.log(float(n))
    return _clean(aic, 3), _clean(bic, 3)


def _fit_metrics(
    y: np.ndarray, y_hat: np.ndarray, n_predictors: int
) -> tuple[float, float, float, float | None, float | None]:
    """Return (r_squared, adj_r_squared, rmse, aic, bic) evaluated on original-scale y."""
    n = int(y.size)
    resid = y - y_hat
    rss = float(resid @ resid)
    dy = y - float(y.mean())
    tss = float(dy @ dy)
    r2 = 1.0 - (rss / tss) if tss > 0.0 else 0.0
    r2 = max(-1.0, min(1.0, r2))
    denom_adj = n - n_predictors - 1
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / denom_adj if denom_adj > 0 else r2
    rmse = math.sqrt(max(0.0, rss / float(n))) if n > 0 else 0.0
    aic, bic = _aic_bic(n, rss, n_predictors + 2)
    return r2, adj_r2, rmse, aic, bic


# --------------------------------------------------------------------------- bivariate modeling


def _fit_ols_linear(
    x: np.ndarray, y: np.ndarray, grid_x: np.ndarray
) -> tuple[dict[str, Any], np.ndarray]:
    n = int(x.size)
    mx = float(x.mean())
    my = float(y.mean())
    dx = x - mx
    dy = y - my
    sxx = float(dx @ dx)
    syy = float(dy @ dy)
    sxy = float(dx @ dy)
    slope = sxy / sxx
    intercept = my - slope * mx
    r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy))) if syy > 0.0 else 0.0
    y_hat = intercept + slope * x
    resid = y - y_hat
    rss = float(resid @ resid)
    dof = n - 2
    s_e2 = rss / float(dof) if dof > 0 else 0.0
    s_e = math.sqrt(max(0.0, s_e2))
    slope_se = math.sqrt(max(0.0, s_e2 / sxx)) if sxx > 0.0 else 0.0
    intercept_se = math.sqrt(max(0.0, s_e2 * (1.0 / n + (mx * mx) / sxx))) if sxx > 0.0 else 0.0
    if slope_se > 0.0:
        t_stat = slope / slope_se
        p_val = t_sf_two_sided(abs(t_stat), float(dof))
    else:
        t_stat = math.inf if abs(slope) > 0.0 else 0.0
        p_val = 0.0 if abs(slope) > 0.0 else 1.0

    r2, adj_r2, rmse, aic, bic = _fit_metrics(y, y_hat, n_predictors=1)
    t_crit = t_crit_two_sided(float(dof), 0.05) if dof >= 1 else 1.96
    grid_y = intercept + slope * grid_x
    lev = (1.0 / n) + ((grid_x - mx) ** 2) / sxx
    ci_half = t_crit * s_e * np.sqrt(np.maximum(lev, 0.0))
    pi_half = t_crit * s_e * np.sqrt(np.maximum(1.0 + lev, 0.0))

    model = {
        "name": "ols_linear",
        "label": "OLS Linear",
        "available": True,
        "slope": _clean(slope, 6),
        "intercept": _clean(intercept, 6),
        "slope_se": _clean(slope_se, 6),
        "intercept_se": _clean(intercept_se, 6),
        "r": _clean(r, 4),
        "r_squared": _clean(r2, 4),
        "adj_r_squared": _clean(adj_r2, 4),
        "t_stat": _clean(t_stat, 4),
        "p_value": _clean(p_val, 6),
        "dof": dof,
        "rmse": _clean(rmse, 6),
        "aic": aic,
        "bic": bic,
        "equation": f"y = {intercept:.4g} + {slope:.4g}·x",
        "curve": {
            "x": _clean_list(grid_x, 6),
            "y_hat": _clean_list(grid_y, 6),
            "ci95_low": _clean_list(grid_y - ci_half, 6),
            "ci95_high": _clean_list(grid_y + ci_half, 6),
            "pi95_low": _clean_list(grid_y - pi_half, 6),
            "pi95_high": _clean_list(grid_y + pi_half, 6),
        },
    }
    return model, y_hat


def _fit_theil_sen(x: np.ndarray, y: np.ndarray, grid_x: np.ndarray) -> dict[str, Any] | None:
    n = int(x.size)
    if n < 3:
        return None
    if n > 500:
        order = np.argsort(x, kind="mergesort")
        pick = downsample_indices(n, limit=500)
        xs = x[order[pick]]
        ys = y[order[pick]]
    else:
        xs, ys = x, y
    m = int(xs.size)
    iu, ju = np.triu_indices(m, k=1)
    dx = xs[ju] - xs[iu]
    nz = dx != 0.0
    if not bool(nz.any()):
        return None
    slopes = (ys[ju[nz]] - ys[iu[nz]]) / dx[nz]
    slope = float(np.median(slopes))
    intercept = float(np.median(ys - slope * xs))
    y_hat_all = intercept + slope * x
    resid = y - y_hat_all
    mad = float(np.median(np.abs(resid - float(np.median(resid)))))
    r2, adj_r2, rmse, aic, bic = _fit_metrics(y, y_hat_all, n_predictors=1)
    grid_y = intercept + slope * grid_x
    return {
        "name": "theil_sen_robust",
        "label": "Robust Theil–Sen",
        "available": True,
        "slope": _clean(slope, 6),
        "intercept": _clean(intercept, 6),
        "mad_residual": _clean(mad, 6),
        "r_squared": _clean(r2, 4),
        "adj_r_squared": _clean(adj_r2, 4),
        "rmse": _clean(rmse, 6),
        "aic": aic,
        "bic": bic,
        "equation": f"y = {intercept:.4g} + {slope:.4g}·x (median slope)",
        "curve": {
            "x": _clean_list(grid_x, 6),
            "y_hat": _clean_list(grid_y, 6),
        },
    }


def _fit_polynomial(
    x: np.ndarray, y: np.ndarray, grid_x: np.ndarray, degree: int
) -> tuple[dict[str, Any] | None, np.ndarray | None]:
    n = int(x.size)
    if n < degree + 3 or np.unique(x).size < degree + 1:
        return None, None
    mx = float(x.mean())
    sx = float(np.std(x, ddof=0))
    if sx <= 0.0:
        return None, None
    z = (x - mx) / sx
    design = np.column_stack([z**p for p in range(degree + 1)])
    coef_z, _, rank, _ = np.linalg.lstsq(design, y, rcond=None)
    if rank < degree + 1 or not bool(np.isfinite(coef_z).all()):
        return None, None
    y_hat = design @ coef_z
    resid = y - y_hat
    rss = float(resid @ resid)
    dy = y - float(y.mean())
    tss = float(dy @ dy)
    dof_reg = degree
    dof_res = n - degree - 1
    if dof_res <= 0:
        return None, None
    s_e2 = rss / float(dof_res)
    ms_reg = max(0.0, tss - rss) / float(dof_reg)
    if s_e2 > 0.0:
        f_stat = ms_reg / s_e2
        p_val = f_sf(f_stat, float(dof_reg), float(dof_res))
    else:
        f_stat = math.inf if ms_reg > 0.0 else 0.0
        p_val = 0.0 if ms_reg > 0.0 else 1.0

    r2, adj_r2, rmse, aic, bic = _fit_metrics(y, y_hat, n_predictors=degree)
    gz = (grid_x - mx) / sx
    g_design = np.column_stack([gz**p for p in range(degree + 1)])
    grid_y = g_design @ coef_z

    # Exact pointwise 95% confidence band from (Z^T Z)^-1 covariance.
    ztz_inv = np.linalg.pinv(design.T @ design)
    lev = np.einsum("ij,jk,ik->i", g_design, ztz_inv, g_design)
    t_crit = t_crit_two_sided(float(dof_res), 0.05)
    ci_half = t_crit * math.sqrt(max(0.0, s_e2)) * np.sqrt(np.maximum(lev, 0.0))

    # Convert centered-scaled z coefficients back to centered (x - mx) scale for readability.
    centered_coefs = [float(coef_z[p] / (sx**p)) for p in range(degree + 1)]
    name = "polynomial_quadratic" if degree == 2 else "polynomial_cubic"
    label = "Polynomial (Quadratic)" if degree == 2 else "Polynomial (Cubic)"
    terms = [f"{centered_coefs[0]:.4g}"]
    for p in range(1, degree + 1):
        terms.append(f"{centered_coefs[p]:+.4g}·(x−{mx:.4g})^{p}")

    model = {
        "name": name,
        "label": label,
        "available": True,
        "degree": degree,
        "x_center": _clean(mx, 6),
        "centered_coefficients": [_clean(c, 6) for c in centered_coefs],
        "r_squared": _clean(r2, 4),
        "adj_r_squared": _clean(adj_r2, 4),
        "f_stat": _clean(f_stat, 4),
        "p_value": _clean(p_val, 6),
        "dof_reg": dof_reg,
        "dof_res": dof_res,
        "rmse": _clean(rmse, 6),
        "aic": aic,
        "bic": bic,
        "equation": f"y = {' '.join(terms)}",
        "curve": {
            "x": _clean_list(grid_x, 6),
            "y_hat": _clean_list(grid_y, 6),
            "ci95_low": _clean_list(grid_y - ci_half, 6),
            "ci95_high": _clean_list(grid_y + ci_half, 6),
        },
    }
    return model, y_hat


def _fit_transformed_curves(
    x: np.ndarray, y: np.ndarray, grid_x: np.ndarray
) -> dict[str, tuple[dict[str, Any], np.ndarray]]:
    out: dict[str, tuple[dict[str, Any], np.ndarray]] = {}
    n = int(x.size)
    pos_x = bool((x > 0.0).all()) and bool((grid_x > 0.0).all())
    pos_y = bool((y > 0.0).all())

    # 1. Log-linear: y = a + b * ln(x)
    if pos_x and n >= 3:
        lx = np.log(x)
        if float(lx.max()) > float(lx.min()):
            mlx = float(lx.mean())
            my = float(y.mean())
            dlx = lx - mlx
            sxx = float(dlx @ dlx)
            if sxx > 1e-24:
                b = float((dlx @ (y - my)) / sxx)
                a = my - b * mlx
                y_hat = a + b * lx
                r2, adj_r2, rmse, aic, bic = _fit_metrics(y, y_hat, n_predictors=1)
                grid_y = a + b * np.log(grid_x)
                out["log_linear"] = (
                    {
                        "name": "log_linear",
                        "label": "Logarithmic (y = a + b·ln x)",
                        "available": True,
                        "a": _clean(a, 6),
                        "b": _clean(b, 6),
                        "r_squared": _clean(r2, 4),
                        "adj_r_squared": _clean(adj_r2, 4),
                        "rmse": _clean(rmse, 6),
                        "aic": aic,
                        "bic": bic,
                        "equation": f"y = {a:.4g} + {b:.4g}·ln(x)",
                        "curve": {
                            "x": _clean_list(grid_x, 6),
                            "y_hat": _clean_list(grid_y, 6),
                        },
                    },
                    y_hat,
                )

    # 2. Power-law: y = a * x^b (fit in log-log space, scored on original-scale y)
    if pos_x and pos_y and n >= 4:
        lx = np.log(x)
        ly = np.log(y)
        if float(lx.max()) > float(lx.min()):
            dlx = lx - float(lx.mean())
            sxx = float(dlx @ dlx)
            if sxx > 1e-24:
                b = float((dlx @ (ly - float(ly.mean()))) / sxx)
                log_a = float(ly.mean()) - b * float(lx.mean())
                if -500.0 < log_a < 500.0 and abs(b) < 20.0:
                    a = math.exp(log_a)
                    with np.errstate(over="ignore", invalid="ignore"):
                        y_hat = a * np.power(x, b)
                        grid_y = a * np.power(grid_x, b)
                    if bool(np.isfinite(y_hat).all()) and bool(np.isfinite(grid_y).all()):
                        r2, adj_r2, rmse, aic, bic = _fit_metrics(y, y_hat, n_predictors=1)
                        out["power_law"] = (
                            {
                                "name": "power_law",
                                "label": "Power Law (y = a·x^b)",
                                "available": True,
                                "a": _clean(a, 6),
                                "b": _clean(b, 6),
                                "r_squared": _clean(r2, 4),
                                "adj_r_squared": _clean(adj_r2, 4),
                                "rmse": _clean(rmse, 6),
                                "aic": aic,
                                "bic": bic,
                                "equation": f"y = {a:.4g}·x^{b:.4g}",
                                "curve": {
                                    "x": _clean_list(grid_x, 6),
                                    "y_hat": _clean_list(grid_y, 6),
                                },
                            },
                            y_hat,
                        )

    # 3. Exponential: y = a * exp(b * (x - x_min))
    if pos_y and n >= 4:
        x0 = float(x.min())
        xs = x - x0
        ly = np.log(y)
        dxs = xs - float(xs.mean())
        sxx = float(dxs @ dxs)
        if sxx > 1e-24:
            b = float((dxs @ (ly - float(ly.mean()))) / sxx)
            log_a = float(ly.mean()) - b * float(xs.mean())
            if -500.0 < log_a < 500.0 and abs(b * float(xs.max())) < 500.0:
                a0 = math.exp(log_a)
                with np.errstate(over="ignore", invalid="ignore"):
                    y_hat = a0 * np.exp(b * xs)
                    grid_y = a0 * np.exp(b * (grid_x - x0))
                if bool(np.isfinite(y_hat).all()) and bool(np.isfinite(grid_y).all()):
                    r2, adj_r2, rmse, aic, bic = _fit_metrics(y, y_hat, n_predictors=1)
                    out["exponential"] = (
                        {
                            "name": "exponential",
                            "label": "Exponential (y = a·e^(b·x))",
                            "available": True,
                            "a_at_xmin": _clean(a0, 6),
                            "x_origin": _clean(x0, 6),
                            "b": _clean(b, 6),
                            "r_squared": _clean(r2, 4),
                            "adj_r_squared": _clean(adj_r2, 4),
                            "rmse": _clean(rmse, 6),
                            "aic": aic,
                            "bic": bic,
                            "equation": f"y = {a0:.4g}·exp({b:.4g}·(x−{x0:.4g}))",
                            "curve": {
                                "x": _clean_list(grid_x, 6),
                                "y_hat": _clean_list(grid_y, 6),
                            },
                        },
                        y_hat,
                    )

    return out


def _fit_lowess(x: np.ndarray, y: np.ndarray, grid_x: np.ndarray) -> dict[str, Any] | None:
    """Tricube locally linear smoother (LOWESS) with 2 bisquare IRLS robustness passes."""
    n = int(x.size)
    if n < 6 or np.unique(x).size < 4:
        return None
    order = np.argsort(x, kind="mergesort")
    if n > 600:
        pick = downsample_indices(n, limit=600)
        xs = x[order[pick]]
        ys = y[order[pick]]
    else:
        xs = x[order]
        ys = y[order]

    m = int(xs.size)
    frac = max(0.32, min(0.75, 14.0 / float(m)))
    k_neighbors = max(4, min(m, int(math.ceil(frac * m))))
    rob_weights = np.ones(m, dtype=np.float64)

    def _eval_at(
        targets: np.ndarray, rweights: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        y_out = np.empty(targets.size, dtype=np.float64)
        q25_out = np.empty(targets.size, dtype=np.float64)
        q75_out = np.empty(targets.size, dtype=np.float64)
        for idx, x0 in enumerate(targets):
            dists = np.abs(xs - x0)
            part = np.argpartition(dists, k_neighbors - 1)[:k_neighbors]
            h = float(dists[part].max())
            if h <= 0.0:
                y_out[idx] = float(ys[part].mean())
                q25_out[idx], q75_out[idx] = (
                    float(np.percentile(ys[part], 25.0)),
                    float(np.percentile(ys[part], 75.0)),
                )
                continue
            u = np.clip(dists[part] / (h * 1.0001), 0.0, 1.0)
            w = ((1.0 - u**3) ** 3) * rweights[part]
            w_sum = float(w.sum())
            if w_sum <= 1e-18:
                y_out[idx] = float(ys[part].mean())
                q25_out[idx], q75_out[idx] = (
                    float(np.percentile(ys[part], 25.0)),
                    float(np.percentile(ys[part], 75.0)),
                )
                continue
            dx = xs[part] - x0
            xw = w * dx
            swx = float(xw.sum())
            swxx = float((xw * dx).sum())
            swy = float((w * ys[part]).sum())
            swxy = float((xw * ys[part]).sum())
            det = w_sum * swxx - swx * swx
            if det > 1e-18 * w_sum * max(1.0, swxx):
                y_fit = (swxx * swy - swx * swxy) / det
            else:
                y_fit = swy / w_sum
            y_out[idx] = y_fit
            # Local spread ribbon from neighbor quartiles around smoothed center.
            local_res = ys[part] - y_fit
            q25_out[idx] = y_fit + float(np.percentile(local_res, 25.0))
            q75_out[idx] = y_fit + float(np.percentile(local_res, 75.0))
        return y_out, q25_out, q75_out

    for _ in range(2):
        fitted_s, _, _ = _eval_at(xs, rob_weights)
        res = np.abs(ys - fitted_s)
        s = float(np.median(res))
        if s <= 1e-12:
            break
        u = np.clip(res / (6.0 * s), 0.0, 1.0)
        rob_weights = (1.0 - u * u) ** 2

    grid_y, grid_q25, grid_q75 = _eval_at(grid_x, rob_weights)
    # Approximate original-sample R^2 by interpolating the smooth curve onto x.
    y_hat_all = np.interp(x, grid_x, grid_y)
    r2, _, rmse, _, _ = _fit_metrics(y, y_hat_all, n_predictors=2)
    return {
        "name": "lowess",
        "label": "LOWESS Non-Parametric",
        "available": True,
        "bandwidth_frac": _clean(frac, 3),
        "r_squared": _clean(r2, 4),
        "rmse": _clean(rmse, 6),
        "equation": f"Local tricube linear smoother (span={frac:.2f})",
        "curve": {
            "x": _clean_list(grid_x, 6),
            "y_hat": _clean_list(grid_y, 6),
            "q25_low": _clean_list(grid_q25, 6),
            "q75_high": _clean_list(grid_q75, 6),
        },
    }


def _fit_4pl(
    x: np.ndarray, y: np.ndarray, grid_x: np.ndarray
) -> tuple[dict[str, Any] | None, np.ndarray | None]:
    """Fit 4-Parameter Logistic dose-response: y = bottom + (top - bottom) / (1 + (x / ec50)^hill).

    Uses damped Levenberg-Marquardt with analytic Jacobian in log(ec50) space. Explicitly
    reports ``converged=False`` and withholds curve when the data does not support a stable
    sigmoid fit (per IMPLEMENTATION_PLAN.md M4).
    """
    n = int(x.size)
    if n < 6 or not bool((x > 0.0).all()):
        return None, None
    uniq_x = np.unique(x)
    x_min, x_max = float(uniq_x[0]), float(uniq_x[-1])
    if uniq_x.size < 5 or (x_max / x_min) < 5.0:
        return None, None

    log_x = np.log(x)
    log_xmin, log_xmax = float(log_x.min()), float(log_x.max())
    y_min, y_max = float(y.min()), float(y.max())
    y_span = y_max - y_min
    if y_span <= 0.0:
        return None, None

    # Estimate monotonicity direction from lowest vs highest dose quartile.
    q_lo = np.percentile(x, 25.0)
    q_hi = np.percentile(x, 75.0)
    low_y = float(np.median(y[x <= q_lo]))
    high_y = float(np.median(y[x >= q_hi]))
    # Model: y = d + (a - d) / (1 + exp(b * (log_x - log_c)))
    # When b > 0: as x -> 0, y -> a (left asymptote); as x -> inf, y -> d (right asymptote).
    # We map bottom = min(a, d), top = max(a, d) and allow both positive & negative hill slopes.
    init_candidates = [
        np.array([low_y, 1.0, 0.5 * (log_xmin + log_xmax), high_y], dtype=np.float64),
        np.array([high_y, -1.0, 0.5 * (log_xmin + log_xmax), low_y], dtype=np.float64),
    ]

    best_params: np.ndarray | None = None
    best_rss = math.inf
    converged_any = False

    def _eval_4pl(p: np.ndarray, lx: np.ndarray) -> np.ndarray:
        a, b, lc, d = p
        z = np.clip(b * (lx - lc), -60.0, 60.0)
        return d + (a - d) / (1.0 + np.exp(z))

    lo_lc = log_xmin - 3.0
    hi_lc = log_xmax + 3.0
    lo_y_bound = y_min - 2.0 * y_span
    hi_y_bound = y_max + 2.0 * y_span

    for p0 in init_candidates:
        p = p0.copy()
        lam = 1e-2
        y_pred = _eval_4pl(p, log_x)
        resid = y - y_pred
        rss = float(resid @ resid)
        conv = False
        for _ in range(80):
            a, b, lc, d = p
            z = np.clip(b * (log_x - lc), -60.0, 60.0)
            ez = np.exp(z)
            inv1 = 1.0 / (1.0 + ez)
            inv2 = inv1 * inv1
            df_da = inv1
            df_dd = 1.0 - inv1
            common = -(a - d) * ez * inv2
            df_db = common * (log_x - lc)
            df_dlc = -common * b
            jac = np.column_stack([df_da, df_db, df_dlc, df_dd])
            jtj = jac.T @ jac
            jtr = jac.T @ resid
            diag = np.maximum(np.diag(jtj), 1e-6)
            step_mat = jtj + lam * np.diag(diag)
            try:
                delta = np.linalg.solve(step_mat, jtr)
            except np.linalg.LinAlgError:
                lam *= 10.0
                continue
            cand = p + delta
            cand[0] = float(np.clip(cand[0], lo_y_bound, hi_y_bound))
            cand[1] = float(np.clip(cand[1], -15.0, 15.0))
            cand[2] = float(np.clip(cand[2], lo_lc, hi_lc))
            cand[3] = float(np.clip(cand[3], lo_y_bound, hi_y_bound))
            cand_pred = _eval_4pl(cand, log_x)
            cand_res = y - cand_pred
            cand_rss = float(cand_res @ cand_res)
            if cand_rss < rss:
                rel_imp = (rss - cand_rss) / max(rss, 1e-18)
                p = cand
                resid = cand_res
                rss = cand_rss
                lam = max(lam * 0.3, 1e-9)
                if rel_imp < 1e-10 and float(np.linalg.norm(delta)) < 1e-7:
                    conv = True
                    break
            else:
                lam = min(lam * 5.0, 1e12)
                if lam >= 1e11:
                    break
        if rss < best_rss:
            best_rss = rss
            best_params = p
            converged_any = conv or (rss < 0.7 * float(((y - y.mean()) ** 2).sum()))

    if best_params is None:
        return None, None

    a, b, lc, d = best_params
    ec50 = math.exp(float(lc))
    y_hat = _eval_4pl(best_params, log_x)
    r2, adj_r2, rmse, aic, bic = _fit_metrics(y, y_hat, n_predictors=3)
    in_domain_ec50 = (x_min * 0.1) <= ec50 <= (x_max * 10.0)
    valid_sigmoid = converged_any and r2 >= 0.25 and abs(b) >= 0.15 and in_domain_ec50

    if not valid_sigmoid:
        return (
            {
                "name": "four_param_logistic",
                "label": "4PL Dose-Response Sigmoid",
                "available": False,
                "converged": False,
                "reason": "Data does not converge to a bounded sigmoidal dose-response curve.",
            },
            None,
        )

    bottom = min(float(a), float(d))
    top = max(float(a), float(d))
    grid_y = _eval_4pl(best_params, np.log(grid_x))
    return (
        {
            "name": "four_param_logistic",
            "label": "4PL Dose-Response Sigmoid",
            "available": True,
            "converged": True,
            "bottom": _clean(bottom, 6),
            "top": _clean(top, 6),
            "ec50": _clean(ec50, 6),
            "hill_slope": _clean(float(b), 4),
            "left_asymptote": _clean(float(a), 6),
            "right_asymptote": _clean(float(d), 6),
            "r_squared": _clean(r2, 4),
            "adj_r_squared": _clean(adj_r2, 4),
            "rmse": _clean(rmse, 6),
            "aic": aic,
            "bic": bic,
            "equation": f"y = {d:.4g} + ({a:.4g}−{d:.4g}) / (1 + (x/{ec50:.4g})^{b:.3g})",
            "curve": {
                "x": _clean_list(grid_x, 6),
                "y_hat": _clean_list(grid_y, 6),
            },
        },
        y_hat,
    )


def _residual_diagnostics(x: np.ndarray, y: np.ndarray, y_hat: np.ndarray) -> dict[str, Any]:
    resid = y - y_hat
    n = int(resid.size)
    sd_r = float(np.std(resid, ddof=1)) if n >= 2 else 0.0
    std_r = resid / sd_r if sd_r > 1e-18 else np.zeros_like(resid)
    outlier_count = int(np.count_nonzero(np.abs(std_r) > 3.0))

    # Breusch-Pagan test: regress e^2 on x; LM = n * R^2 ~ chi2(df=1).
    bp_p: float | None = None
    if n >= 6:
        e2 = resid * resid
        de2 = e2 - float(e2.mean())
        dx = x - float(x.mean())
        sxx = float(dx @ dx)
        see = float(de2 @ de2)
        if sxx > 1e-24 and see > 1e-24:
            r2_e2 = min(1.0, ((float(dx @ de2)) ** 2) / (sxx * see))
            bp_p = _clean(chi2_sf(float(n) * r2_e2, 1.0), 6)
        else:
            bp_p = 1.0

    pick = downsample_indices(n, limit=320)
    pts = [
        [_clean(float(y_hat[i]), 6), _clean(float(resid[i]), 6), _clean(float(std_r[i]), 3)]
        for i in pick
    ]
    return {
        "points": pts,
        "breusch_pagan_p": bp_p,
        "heteroscedastic_warning": bool(bp_p is not None and bp_p < 0.01),
        "outlier_count": outlier_count,
        "residual_sd": _clean(sd_r, 6),
    }


def fit_bivariate_models(
    x: np.ndarray,
    y: np.ndarray,
    *,
    eval_points: int = 64,
) -> dict[str, Any]:
    """Fit OLS, Theil-Sen, polynomial, log/power/exp, LOWESS, and 4PL models on finite pairs."""
    finite = np.isfinite(x) & np.isfinite(y)
    xf = x[finite].astype(np.float64, copy=False)
    yf = y[finite].astype(np.float64, copy=False)
    n = int(xf.size)
    if n < 3 or float(xf.max()) == float(xf.min()) or float(yf.max()) == float(yf.min()):
        return {
            "n": n,
            "fit_available": False,
            "models": {},
            "recommended_model": None,
            "nonlinearity_detected": False,
            "residual_diagnostics": {},
        }

    x_min, x_max = float(xf.min()), float(xf.max())
    grid_x = np.linspace(x_min, x_max, eval_points)
    models: dict[str, dict[str, Any]] = {}
    y_hats: dict[str, np.ndarray] = {}

    ols_model, ols_yhat = _fit_ols_linear(xf, yf, grid_x)
    models["ols_linear"] = ols_model
    y_hats["ols_linear"] = ols_yhat

    ts_model = _fit_theil_sen(xf, yf, grid_x)
    if ts_model is not None:
        models["theil_sen_robust"] = ts_model

    for deg in (2, 3):
        pm, pyh = _fit_polynomial(xf, yf, grid_x, deg)
        if pm is not None and pyh is not None:
            models[pm["name"]] = pm
            y_hats[pm["name"]] = pyh

    for name, (tm, tyh) in _fit_transformed_curves(xf, yf, grid_x).items():
        models[name] = tm
        y_hats[name] = tyh

    lowess_model = _fit_lowess(xf, yf, grid_x)
    if lowess_model is not None:
        models["lowess"] = lowess_model

    m4pl, y4pl = _fit_4pl(xf, yf, grid_x)
    if m4pl is not None:
        models["four_param_logistic"] = m4pl
        if y4pl is not None:
            y_hats["four_param_logistic"] = y4pl

    # Select lowest-AIC parametric model; flag nonlinearity when improvement is substantive.
    parametric_keys = (
        "ols_linear",
        "polynomial_quadratic",
        "polynomial_cubic",
        "log_linear",
        "power_law",
        "exponential",
        "four_param_logistic",
    )
    ols_aic = ols_model.get("aic")
    ols_adj_r2 = ols_model.get("adj_r_squared") or 0.0
    recommended = "ols_linear"
    best_aic = ols_aic if ols_aic is not None else math.inf
    nonlinearity = False
    for key in parametric_keys:
        if key == "ols_linear" or key not in models:
            continue
        m = models[key]
        if not m.get("available"):
            continue
        m_aic = m.get("aic")
        m_adj_r2 = m.get("adj_r_squared") or 0.0
        if m_aic is not None and m_aic < best_aic:
            if ols_aic is not None and (ols_aic - m_aic) >= 6.0 and (m_adj_r2 - ols_adj_r2) >= 0.04:
                best_aic = m_aic
                recommended = key
                nonlinearity = True

    res_diags: dict[str, dict[str, Any]] = {
        "ols_linear": _residual_diagnostics(xf, yf, y_hats["ols_linear"])
    }
    if recommended != "ols_linear" and recommended in y_hats:
        res_diags[recommended] = _residual_diagnostics(xf, yf, y_hats[recommended])

    return {
        "n": n,
        "fit_available": True,
        "x_min": _clean(x_min, 6),
        "x_max": _clean(x_max, 6),
        "y_min": _clean(float(yf.min()), 6),
        "y_max": _clean(float(yf.max()), 6),
        "models": models,
        "recommended_model": recommended,
        "nonlinearity_detected": nonlinearity,
        "residual_diagnostics": res_diags,
    }


# --------------------------------------------------------------------------- group inference


def _violin_kde(vals: np.ndarray, n_grid: int = 15) -> dict[str, Any] | None:
    """Return normalized 15-point KDE half-widths, or None when density is undefined (M3)."""
    n = int(vals.size)
    if n < 4:
        return None
    vmin, vmax = float(vals.min()), float(vals.max())
    if vmax <= vmin:
        return None
    sd = float(np.std(vals, ddof=1))
    iqr = float(np.percentile(vals, 75.0) - np.percentile(vals, 25.0))
    scale = min(sd, iqr / 1.34) if iqr > 0.0 else sd
    if scale <= 0.0:
        scale = (vmax - vmin) / 4.0
    bw = max(1e-9, 0.9 * scale * (n ** (-0.2)))
    grid = np.linspace(vmin, vmax, n_grid)
    # Subsample KDE support deterministically when group is very large so it stays < 1 ms.
    sample = vals if n <= 500 else vals[downsample_indices(n, limit=500)]
    u = (grid[:, None] - sample[None, :]) / bw
    dens = np.exp(-0.5 * u * u).mean(axis=1)
    dmax = float(dens.max())
    if dmax <= 0.0 or not math.isfinite(dmax):
        return None
    norm = dens / dmax
    return {
        "values": _clean_list(grid, 6),
        "density": _clean_list(norm, 4),
    }


def _welch_t_pair(a: np.ndarray, b: np.ndarray) -> dict[str, Any] | None:
    na, nb = int(a.size), int(b.size)
    if na < 2 or nb < 2:
        return None
    ma, mb = float(a.mean()), float(b.mean())
    va = float(np.var(a, ddof=1))
    vb = float(np.var(b, ddof=1))
    diff = ma - mb
    se2 = va / na + vb / nb
    if se2 <= 0.0:
        t_stat = 0.0 if diff == 0.0 else math.copysign(math.inf, diff)
        dof = float(na + nb - 2)
        p_val = 1.0 if diff == 0.0 else 0.0
        ci_lo = ci_hi = diff
    else:
        se = math.sqrt(se2)
        t_stat = diff / se
        denom = ((va / na) ** 2) / (na - 1) + ((vb / nb) ** 2) / (nb - 1)
        dof = (se2 * se2) / denom if denom > 0.0 else float(na + nb - 2)
        p_val = t_sf_two_sided(abs(t_stat), dof)
        t_crit = t_crit_two_sided(dof, 0.05)
        ci_lo = diff - t_crit * se
        ci_hi = diff + t_crit * se

    pooled_var = ((na - 1) * va + (nb - 1) * vb) / float(na + nb - 2)
    if pooled_var > 0.0:
        cohens_d = diff / math.sqrt(pooled_var)
        df_tot = float(na + nb - 2)
        j_corr = 1.0 - 3.0 / (4.0 * df_tot - 1.0) if df_tot > 1.0 else 1.0
        hedges_g = cohens_d * j_corr
    else:
        cohens_d = 0.0 if diff == 0.0 else None
        hedges_g = 0.0 if diff == 0.0 else None

    return {
        "t_stat": _clean(t_stat, 4),
        "dof": _clean(dof, 3),
        "p_value": _clean(p_val, 6),
        "mean_diff": _clean(diff, 6),
        "ci95_low": _clean(ci_lo, 6),
        "ci95_high": _clean(ci_hi, 6),
        "cohens_d": _clean(cohens_d, 4) if cohens_d is not None else None,
        "hedges_g": _clean(hedges_g, 4) if hedges_g is not None else None,
    }


def _mann_whitney_pair(a: np.ndarray, b: np.ndarray) -> dict[str, Any] | None:
    na, nb = int(a.size), int(b.size)
    if na < 2 or nb < 2:
        return None
    combined = np.concatenate([a, b])
    ranks, tie_sum = _average_ranks_1d(combined)
    r1 = float(ranks[:na].sum())
    u1 = r1 - na * (na + 1) / 2.0
    mu = na * nb / 2.0
    n_tot = float(na + nb)
    var_u = (na * nb / 12.0) * ((n_tot + 1.0) - tie_sum / (n_tot * (n_tot - 1.0)))
    if var_u <= 0.0:
        z_stat = 0.0
        p_val = 1.0
    else:
        # Continuity correction matches scipy.stats.mannwhitneyu(..., use_continuity=True).
        diff_u = abs(u1 - mu)
        z_stat = max(0.0, diff_u - 0.5) / math.sqrt(var_u)
        if u1 < mu:
            z_stat = -z_stat
        p_val = norm_sf_two_sided(abs(z_stat))
    r_rb = (2.0 * u1) / float(na * nb) - 1.0
    return {
        "u_stat": _clean(u1, 3),
        "z_stat": _clean(z_stat, 4),
        "p_value": _clean(p_val, 6),
        "rank_biserial_r": _clean(r_rb, 4),
    }


def _welch_anova(arrays: Sequence[np.ndarray]) -> dict[str, Any] | None:
    """Welch (1951) heteroscedastic one-way ANOVA for k >= 2 groups with positive variance."""
    valid = [a for a in arrays if a.size >= 2]
    k = len(valid)
    if k < 2:
        return None
    ns = np.array([a.size for a in valid], dtype=np.float64)
    means = np.array([float(a.mean()) for a in valid], dtype=np.float64)
    vars_ = np.array([float(np.var(a, ddof=1)) for a in valid], dtype=np.float64)
    if bool((vars_ <= 0.0).any()):
        return None
    w = ns / vars_
    w_sum = float(w.sum())
    x_bar = float((w * means).sum() / w_sum)
    f_num = float((w * ((means - x_bar) ** 2)).sum()) / float(k - 1)
    lam_terms = ((1.0 - w / w_sum) ** 2) / (ns - 1.0)
    lam = float(lam_terms.sum())
    denom_corr = 1.0 + (2.0 * (k - 2) / float(k * k - 1)) * lam
    f_stat = f_num / denom_corr if denom_corr > 0.0 else 0.0
    df1 = float(k - 1)
    df2 = (k * k - 1.0) / (3.0 * lam) if lam > 0.0 else float(ns.sum() - k)
    p_val = f_sf(f_stat, df1, df2)
    return {
        "f_stat": _clean(f_stat, 4),
        "df1": int(k - 1),
        "df2": _clean(df2, 3),
        "p_value": _clean(p_val, 6),
    }


def compare_groups_models(
    values: np.ndarray,
    codes: np.ndarray,
    labels: Sequence[str],
    *,
    max_shown_groups: int = 10,
) -> dict[str, Any]:
    """Compute per-group uncertainty/violins plus parametric, non-parametric & post-hoc tests."""
    valid = (codes >= 0) & np.isfinite(values)
    v_all = values[valid].astype(np.float64, copy=False)
    c_all = codes[valid].astype(np.int64, copy=False)
    n_total = int(v_all.size)
    if n_total == 0:
        return {
            "n_valid": 0,
            "groups": [],
            "tests": {},
            "post_hoc": [],
            "assumptions": {},
        }

    present_codes = [g for g in range(len(labels)) if bool((c_all == g).any())]
    by_code: dict[int, np.ndarray] = {g: v_all[c_all == g] for g in present_codes}
    total_groups = len(present_codes)
    truncated = total_groups > max_shown_groups
    if truncated:
        ordered_codes = sorted(present_codes, key=lambda g: (-by_code[g].size, labels[g].lower()))[
            :max_shown_groups
        ]
    else:
        ordered_codes = present_codes

    groups_out: list[dict[str, Any]] = []
    for g in ordered_codes:
        arr = by_code[g]
        ng = int(arr.size)
        mean = float(arr.mean())
        sd = float(np.std(arr, ddof=1)) if ng >= 2 else 0.0
        sem = sd / math.sqrt(float(ng)) if ng >= 2 else 0.0
        if ng >= 2 and sem > 0.0:
            t_c = t_crit_two_sided(float(ng - 1), 0.05)
            ci_lo = mean - t_c * sem
            ci_hi = mean + t_c * sem
        else:
            ci_lo = ci_hi = mean
        q25, med, q75 = (float(q) for q in np.percentile(arr, (25.0, 50.0, 75.0)))
        groups_out.append(
            {
                "group": labels[g],
                "n": ng,
                "mean": _clean(mean, 6),
                "sd": _clean(sd, 6),
                "sem": _clean(sem, 6),
                "ci95_low": _clean(ci_lo, 6),
                "ci95_high": _clean(ci_hi, 6),
                "min": _clean(float(arr.min()), 6),
                "q25": _clean(q25, 6),
                "median": _clean(med, 6),
                "q75": _clean(q75, 6),
                "max": _clean(float(arr.max()), 6),
                "n_zero": int(np.count_nonzero(arr == 0.0)),
                "violin_profile": _violin_kde(arr),
            }
        )

    # Hypothesis testing across all non-empty groups (full dataset, not truncated subset).
    group_arrays = [by_code[g] for g in present_codes]
    k = len(group_arrays)
    tests: dict[str, Any] = {}
    post_hoc: list[dict[str, Any]] = []

    if k == 2:
        wt = _welch_t_pair(group_arrays[0], group_arrays[1])
        mw = _mann_whitney_pair(group_arrays[0], group_arrays[1])
        if wt is not None:
            tests["welch_t"] = wt
        if mw is not None:
            tests["mann_whitney_u"] = mw
    elif k >= 3:
        grand = float(v_all.mean())
        dev_all = v_all - grand
        ss_tot = float(dev_all @ dev_all)
        ss_between = sum(float(a.size) * ((float(a.mean()) - grand) ** 2) for a in group_arrays)
        ss_within = max(0.0, ss_tot - ss_between)
        df_b = k - 1
        df_w = n_total - k
        if df_w >= 1 and ss_tot > 0.0:
            ms_b = ss_between / float(df_b)
            ms_w = ss_within / float(df_w)
            f_stat = ms_b / ms_w if ms_w > 0.0 else math.inf
            p_val = f_sf(f_stat, float(df_b), float(df_w))
            eta2 = max(0.0, min(1.0, ss_between / ss_tot))
            omega2 = max(0.0, (ss_between - df_b * ms_w) / (ss_tot + ms_w))
            tests["anova_one_way"] = {
                "f_stat": _clean(f_stat, 4),
                "df_between": df_b,
                "df_within": df_w,
                "p_value": _clean(p_val, 6),
                "eta_squared": _clean(eta2, 4),
                "omega_squared": _clean(omega2, 4),
            }
        wa = _welch_anova(group_arrays)
        if wa is not None:
            tests["welch_anova"] = wa

        # Kruskal-Wallis H test (tie-corrected).
        ranks, tie_sum = _average_ranks_1d(v_all)
        tie_denom = float(n_total * n_total * n_total - n_total)
        tie_factor = 1.0 - (tie_sum / tie_denom) if tie_denom > 0.0 else 1.0
        h_raw = 12.0 / (n_total * (n_total + 1.0)) * sum(
            (float(ranks[c_all == g].sum()) ** 2) / float(by_code[g].size) for g in present_codes
        ) - 3.0 * (n_total + 1.0)
        h_stat = max(0.0, h_raw / tie_factor) if tie_factor > 1e-12 else 0.0
        p_kw = chi2_sf(h_stat, float(k - 1))
        eps2 = max(0.0, min(1.0, (h_stat - k + 1.0) / float(n_total - k))) if n_total > k else 0.0
        tests["kruskal_wallis"] = {
            "h_stat": _clean(h_stat, 4),
            "dof": k - 1,
            "p_value": _clean(p_kw, 6),
            "epsilon_squared": _clean(eps2, 4),
        }

    # Holm-Bonferroni pairwise post-hoc contrasts (2 <= k <= 10 displayed groups).
    if 2 <= len(ordered_codes) <= 10:
        raw_pairs: list[dict[str, Any]] = []
        for idx_a in range(len(ordered_codes)):
            ga = ordered_codes[idx_a]
            for idx_b in range(idx_a + 1, len(ordered_codes)):
                gb = ordered_codes[idx_b]
                wt = _welch_t_pair(by_code[ga], by_code[gb])
                mw = _mann_whitney_pair(by_code[ga], by_code[gb])
                if wt is None:
                    continue
                raw_pairs.append(
                    {
                        "group_a": labels[ga],
                        "group_b": labels[gb],
                        "mean_diff": wt["mean_diff"],
                        "hedges_g": wt["hedges_g"],
                        "welch_p": wt["p_value"],
                        "mann_whitney_p": mw["p_value"] if mw is not None else None,
                    }
                )
        m_tests = len(raw_pairs)
        if m_tests > 0:
            raw_pairs.sort(
                key=lambda item: (
                    item["welch_p"] if item["welch_p"] is not None else 1.0,
                    item["group_a"],
                    item["group_b"],
                )
            )
            running_max = 0.0
            for rank_idx, item in enumerate(raw_pairs):
                p_raw = item["welch_p"] if item["welch_p"] is not None else 1.0
                adj = min(1.0, p_raw * float(m_tests - rank_idx))
                running_max = max(running_max, adj)
                item["p_holm"] = _clean(running_max, 6)
            post_hoc = raw_pairs[:15]

    # Assumptions & test recommendation.
    vars_ge3 = [float(np.var(a, ddof=1)) for a in group_arrays if a.size >= 3]
    pos_vars = [v for v in vars_ge3 if v > 0.0]
    var_ratio = (max(pos_vars) / min(pos_vars)) if len(pos_vars) >= 2 else 1.0
    min_n = min(int(a.size) for a in group_arrays)
    heteroscedastic = var_ratio > 4.0
    small_sample = min_n < 5
    if k == 2:
        rec_test = "mann_whitney_u" if small_sample else "welch_t"
    elif k >= 3:
        if small_sample:
            rec_test = "kruskal_wallis"
        elif heteroscedastic and "welch_anova" in tests:
            rec_test = "welch_anova"
        else:
            rec_test = "anova_one_way"
    else:
        rec_test = None

    assumptions = {
        "variance_ratio": _clean(var_ratio, 3),
        "heteroscedastic_flag": bool(heteroscedastic),
        "small_sample_flag": bool(small_sample),
        "min_group_n": min_n,
        "recommended_test": rec_test,
        "design_note": (
            "Assumes independent observations; replicate IDs or 1:N linked visits "
            "require entity-level aggregation before inferential interpretation."
        ),
    }

    return {
        "n_valid": n_total,
        "total_groups": total_groups,
        "groups_truncated": truncated,
        "groups": groups_out,
        "tests": tests,
        "post_hoc": post_hoc,
        "assumptions": assumptions,
    }


# ------------------------------------------------------------------------- survival & distribution


def kaplan_meier_curve(
    times: np.ndarray,
    events: np.ndarray,
    *,
    max_points: int = 250,
) -> dict[str, Any]:
    """Exact Kaplan-Meier product-limit survival & ECDF curve with Greenwood 95% CI.

    Handles tied times and right-censoring (events occur before right-censoring at ties).
    """
    t_arr = np.asarray(times, dtype=np.float64)
    e_arr = np.asarray(events, dtype=np.int8)
    valid = np.isfinite(t_arr) & ((e_arr == 0) | (e_arr == 1))
    t_arr = t_arr[valid]
    e_arr = e_arr[valid]
    n_obs = int(t_arr.size)
    if n_obs == 0:
        return {
            "n_obs": 0,
            "n_events": 0,
            "n_right_censored": 0,
            "median_survival": None,
            "points": [],
        }

    unique_t, inv = np.unique(t_arr, return_inverse=True)
    n_u = int(unique_t.size)
    d_counts = np.bincount(inv, weights=(e_arr == 1).astype(np.int64), minlength=n_u).astype(
        np.int64
    )
    c_counts = np.bincount(inv, weights=(e_arr == 0).astype(np.int64), minlength=n_u).astype(
        np.int64
    )

    at_risk = n_obs
    surv = 1.0
    greenwood_sum = 0.0
    median_surv: float | None = None
    raw_pts: list[dict[str, Any]] = []

    for j in range(n_u):
        tj = float(unique_t[j])
        dj = int(d_counts[j])
        cj = int(c_counts[j])
        if dj > 0 and at_risk > 0:
            surv *= 1.0 - float(dj) / float(at_risk)
            if at_risk > dj:
                greenwood_sum += float(dj) / float(at_risk * (at_risk - dj))
            if median_surv is None and surv <= 0.5:
                median_surv = tj
        se = surv * math.sqrt(max(0.0, greenwood_sum))
        ci_lo = max(0.0, surv - 1.959963984540054 * se)
        ci_hi = min(1.0, surv + 1.959963984540054 * se)
        raw_pts.append(
            {
                "t": _clean(tj, 6),
                "at_risk": at_risk,
                "events": dj,
                "censored": cj,
                "survival": _clean(surv, 6),
                "cdf": _clean(1.0 - surv, 6),
                "surv_ci95_low": _clean(ci_lo, 6),
                "surv_ci95_high": _clean(ci_hi, 6),
            }
        )
        at_risk -= dj + cj

    if len(raw_pts) > max_points:
        pick = downsample_indices(len(raw_pts), limit=max_points)
        pts = [raw_pts[int(i)] for i in pick]
    else:
        pts = raw_pts

    return {
        "n_obs": n_obs,
        "n_events": int(d_counts.sum()),
        "n_right_censored": int(c_counts.sum()),
        "median_survival": _clean(median_surv, 6),
        "points": pts,
    }


def analyze_univariate_distribution(
    raw_values: Sequence[Any],
    *,
    is_text_censored: bool = False,
) -> dict[str, Any]:
    """Compute skewness, kurtosis, Jarque-Bera normality, IQR outliers, and ECDF/KM curve."""
    finite_vals: list[float] = []
    km_times: list[float] = []
    km_events: list[int] = []
    n_left_censored = 0
    n_right_censored = 0

    for cell in raw_values:
        if cell is None or isinstance(cell, bool):
            continue
        if isinstance(cell, (int, float)):
            fv = float(cell)
            if math.isfinite(fv):
                finite_vals.append(fv)
                km_times.append(fv)
                km_events.append(1)
            continue
        text = str(cell).strip()
        if not text:
            continue
        try:
            fv = float(text)
            if math.isfinite(fv):
                finite_vals.append(fv)
                km_times.append(fv)
                km_events.append(1)
                continue
        except ValueError:
            pass
        if is_text_censored or isinstance(cell, str):
            m_rc = _RIGHT_CENSOR_PREFIX_RE.match(text) or _RIGHT_CENSOR_PLUS_RE.match(text)
            if m_rc:
                fv = float(m_rc.group(1))
                if math.isfinite(fv):
                    km_times.append(fv)
                    km_events.append(0)
                    n_right_censored += 1
                    continue
            if _LEFT_CENSOR_RE.match(text):
                n_left_censored += 1

    arr = np.asarray(finite_vals, dtype=np.float64)
    n = int(arr.size)
    skewness: float | None = None
    kurtosis: float | None = None
    jb_stat: float | None = None
    normality_p: float | None = None
    iqr_outliers = 0

    if n >= 3:
        mean = float(arr.mean())
        dev = arr - mean
        m2 = float((dev * dev).mean())
        if m2 > 0.0:
            s_pop = math.sqrt(m2)
            skew = float(((dev / s_pop) ** 3).mean())
            kurt_ex = float(((dev / s_pop) ** 4).mean()) - 3.0
            skewness = _clean(skew, 4)
            kurtosis = _clean(kurt_ex, 4)
            if n >= 8:
                jb = (float(n) / 6.0) * (skew * skew + 0.25 * kurt_ex * kurt_ex)
                jb_stat = _clean(jb, 4)
                normality_p = _clean(chi2_sf(jb, 2.0), 6)
        q25, q75 = (float(q) for q in np.percentile(arr, (25.0, 75.0)))
        iqr = q75 - q25
        iqr_outliers = int(np.count_nonzero((arr < q25 - 1.5 * iqr) | (arr > q75 + 1.5 * iqr)))

    km = kaplan_meier_curve(np.asarray(km_times, dtype=np.float64), np.asarray(km_events))
    return {
        "n_finite": n,
        "n_left_censored": n_left_censored,
        "n_right_censored": n_right_censored,
        "skewness": skewness,
        "excess_kurtosis": kurtosis,
        "jarque_bera_stat": jb_stat,
        "normality_p": normality_p,
        "iqr_outlier_count": iqr_outliers,
        "has_right_censoring": n_right_censored > 0,
        "km_curve": km,
    }


# --------------------------------------------------------------------------- multivariate PCA


def compute_pca_biplot(
    matrix: np.ndarray,
    mask: np.ndarray,
    col_names: Sequence[str],
    col_labels: Sequence[str],
    *,
    group_codes: np.ndarray | None = None,
    group_labels: Sequence[str] | None = None,
    source_rows: Sequence[Any] | None = None,
    max_points: int = 450,
) -> dict[str, Any]:
    """Compute standardized complete-case 2D PCA biplot via SVD."""
    n_rows, n_cols = matrix.shape if matrix.ndim == 2 else (0, 0)
    if n_rows < 4 or n_cols < 3:
        return {"available": False, "reason": "Requires at least 3 numeric measures and 4 rows."}

    # Keep top 16 highest-completeness non-constant columns.
    usable: list[tuple[int, int]] = []
    for j in range(n_cols):
        nv = int(mask[:, j].sum())
        if nv < 4:
            continue
        col_v = matrix[mask[:, j], j]
        if float(col_v.max()) > float(col_v.min()):
            usable.append((nv, j))
    usable.sort(key=lambda t: (-t[0], t[1]))
    chosen = [j for _, j in usable[:16]]
    if len(chosen) < 3:
        return {
            "available": False,
            "reason": "Need at least 3 non-constant numeric measures for PCA.",
        }

    complete = mask[:, chosen].all(axis=1)
    idx_complete = np.flatnonzero(complete)
    n_complete = int(idx_complete.size)
    if n_complete < 4:
        return {
            "available": False,
            "reason": f"Only {n_complete} complete-case rows across selected numeric measures.",
        }

    sub = matrix[np.ix_(idx_complete, chosen)].astype(np.float64, copy=False)
    means = sub.mean(axis=0)
    stds = sub.std(axis=0, ddof=1)
    keep_var = stds > 0.0
    if int(keep_var.sum()) < 3:
        return {
            "available": False,
            "reason": "Complete-case subset has fewer than 3 varying columns.",
        }
    if not bool(keep_var.all()):
        chosen = [chosen[k] for k in range(len(chosen)) if keep_var[k]]
        sub = sub[:, keep_var]
        means = means[keep_var]
        stds = stds[keep_var]

    z = (sub - means) / stds
    u, s, vt = np.linalg.svd(z, full_matrices=False)
    eigvals = (s * s) / float(n_complete - 1)
    total_var = float(eigvals.sum())
    if total_var <= 0.0:
        return {"available": False, "reason": "Zero total variance across standardized measures."}

    # Deterministic sign convention: largest-magnitude loading in each PC is positive.
    n_pcs = min(3, vt.shape[0])
    for pc in range(n_pcs):
        max_idx = int(np.argmax(np.abs(vt[pc])))
        if vt[pc, max_idx] < 0.0:
            vt[pc] *= -1.0
            u[:, pc] *= -1.0

    scores = u[:, :2] * s[:2]
    var_ratios = [float(eigvals[k] / total_var) for k in range(n_pcs)]

    # Stratified downsampling across group_codes so no group vanishes on large datasets.
    g_sub = group_codes[idx_complete] if group_codes is not None else None
    if n_complete <= max_points:
        pick_rel = np.arange(n_complete, dtype=np.int64)
    elif g_sub is not None and group_labels:
        picks: list[np.ndarray] = []
        unique_g = np.unique(g_sub)
        for gv in unique_g:
            g_idx = np.flatnonzero(g_sub == gv)
            quota = max(1, int(round(max_points * (g_idx.size / float(n_complete)))))
            picks.append(g_idx[downsample_indices(g_idx.size, limit=quota)])
        pick_rel = np.sort(np.concatenate(picks))[:max_points]
    else:
        pick_rel = downsample_indices(n_complete, limit=max_points)

    points: list[list[Any]] = []
    for rel_i in pick_rel:
        orig_i = int(idx_complete[int(rel_i)])
        g_code = int(g_sub[int(rel_i)]) if g_sub is not None else -1
        s_row = source_rows[orig_i] if source_rows is not None else (orig_i + 1)
        points.append(
            [
                _clean(float(scores[int(rel_i), 0]), 4),
                _clean(float(scores[int(rel_i), 1]), 4),
                g_code,
                s_row,
            ]
        )

    loadings = [
        {
            "column_name": col_names[j],
            "label": col_labels[j],
            "pc1": _clean(float(vt[0, k]), 4),
            "pc2": _clean(float(vt[1, k]), 4),
            "magnitude": _clean(float(math.hypot(vt[0, k], vt[1, k])), 4),
        }
        for k, j in enumerate(chosen)
    ]
    loadings.sort(key=lambda item: -(item["magnitude"] or 0.0))

    return {
        "available": True,
        "n_complete": n_complete,
        "n_excluded": n_rows - n_complete,
        "n_features": len(chosen),
        "explained_variance_ratio": [_clean(v, 4) for v in var_ratios],
        "cumulative_variance_2d": _clean(sum(var_ratios[:2]), 4),
        "eigenvalues": [_clean(float(eigvals[k]), 4) for k in range(n_pcs)],
        "group_labels": list(group_labels) if group_labels else [],
        "loadings": loadings,
        "points": points,
    }
