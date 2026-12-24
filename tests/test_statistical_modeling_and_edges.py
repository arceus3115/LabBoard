"""Comprehensive SciPy-oracle, NIST numerical stability, and adversarial edge-case tests."""

from __future__ import annotations

import json
import math
import time
from typing import Any

import numpy as np
import pytest

from labboard_fabric import FabricWorkspace
from labboard_fabric.server import LabBoardMiddleware
from labboard_fabric.stats_models import (
    analyze_univariate_distribution,
    chi2_sf,
    compare_groups_models,
    compute_pca_biplot,
    f_sf,
    fit_bivariate_models,
    kaplan_meier_curve,
    norm_sf_two_sided,
    t_crit_two_sided,
    t_sf_two_sided,
)
from labboard_fabric.visibility_api import (
    _source_adjusted_trend,
    _source_trends,
    compute_target_model_payload,
    compute_visibility_payload,
)
from labboard_fabric.visibility_engine import NumericPanel, eta_squared, group_sums


def _assert_json_finite(payload: Any) -> None:
    text = json.dumps(payload, allow_nan=False)
    assert isinstance(text, str)


# ----------------------------------------------------------------------- SciPy-oracle special funcs


def test_special_functions_match_scipy_to_1e9() -> None:
    scipy_stats = pytest.importorskip("scipy.stats")

    for z in [0.0, 0.5, 1.96, 3.5, 7.2, 12.0]:
        got = norm_sf_two_sided(z)
        ref = float(2.0 * scipy_stats.norm.sf(z))
        assert math.isclose(got, ref, rel_tol=1e-9, abs_tol=1e-12), (z, got, ref)

    for dof in [1.0, 2.0, 5.0, 12.5, 45.0, 300.0]:
        for t_val in [0.0, 0.8, 2.1, 4.5, 12.0]:
            got = t_sf_two_sided(t_val, dof)
            ref = float(2.0 * scipy_stats.t.sf(t_val, dof))
            assert math.isclose(got, ref, rel_tol=1e-9, abs_tol=1e-12), (dof, t_val, got, ref)
        for alpha in [0.05, 0.01]:
            got_c = t_crit_two_sided(dof, alpha)
            ref_c = float(scipy_stats.t.ppf(1.0 - alpha / 2.0, dof))
            assert math.isclose(got_c, ref_c, rel_tol=1e-7, abs_tol=1e-7), (
                dof,
                alpha,
                got_c,
                ref_c,
            )

    for d1, d2 in [(1.0, 1.0), (1.0, 10.0), (3.0, 24.0), (8.0, 120.0), (4.0, 5.2)]:
        for f_val in [0.0, 0.4, 1.8, 5.5, 22.0]:
            got = f_sf(f_val, d1, d2)
            ref = float(scipy_stats.f.sf(f_val, d1, d2))
            assert math.isclose(got, ref, rel_tol=1e-9, abs_tol=1e-12), (d1, d2, f_val, got, ref)

    for dof in [1.0, 2.0, 5.0, 14.0, 60.0]:
        for x in [0.0, 0.5, 3.84, 15.0, 50.0, 110.0]:
            got = chi2_sf(x, dof)
            ref = float(scipy_stats.chi2.sf(x, dof))
            assert math.isclose(got, ref, rel_tol=1e-9, abs_tol=1e-12), (dof, x, got, ref)


# --------------------------------------------------------------- NIST / high-offset cancellation


def test_high_offset_1e9_cancellation_fixes() -> None:
    # Unpaired row 0 shifts column mean to ~0.833e9 while paired rows sit at 1e9 + {0..4}.
    x = np.array([0.0, 1e9, 1e9 + 1.0, 1e9 + 2.0, 1e9 + 3.0, 1e9 + 4.0], dtype=np.float64)
    y = np.array([np.nan, 10.0, 20.0, 30.0, 40.0, 50.0], dtype=np.float64)
    panel = NumericPanel([x, y], 6)

    mat = panel.pearson_matrix([0, 1])
    assert bool(mat["fit"][0, 1]) is True
    assert math.isclose(float(mat["r"][0, 1]), 1.0, abs_tol=1e-12)
    assert math.isclose(float(mat["slope"][0, 1]), 10.0, rel_tol=1e-9)

    rhos = panel.spearman_pairs([(0, 1)])
    assert math.isclose(float(rhos[0]), 1.0, abs_tol=1e-12)

    # eta_squared with 1e9-offset measure values and missing groups.
    codes = np.array([-1, 0, 0, 1, 1, 1], dtype=np.int32)
    vals = np.array([0.0, 1e9 + 1.0, 1e9 + 1.0, 1e9 + 3.0, 1e9 + 3.0, 1e9 + 3.0])
    p_eta = NumericPanel([vals], 6)
    eta_vals, _, _ = eta_squared(
        group_sums(p_eta, [0], codes, 2),
        panel=p_eta,
        cols=[0],
        codes=codes,
        n_groups=2,
    )
    assert math.isclose(float(eta_vals[0]), 1.0, abs_tol=1e-12)

    # Simpson's paradox with 1e9 offset + ANCOVA source-adjusted partial r.
    xs_s = np.array(
        [1e9 + 1, 1e9 + 2, 1e9 + 3, 1e9 + 4, 1e9 + 10, 1e9 + 11, 1e9 + 12, 1e9 + 13],
        dtype=np.float64,
    )
    ys_s = np.array([10.0, 12.0, 14.0, 16.0, 0.0, 2.0, 4.0, 6.0], dtype=np.float64)
    src = np.array([0, 0, 0, 0, 1, 1, 1, 1], dtype=np.int32)
    trends = _source_trends(xs_s, ys_s, src, 2)
    assert all(math.isclose(t["r"], 1.0, abs_tol=1e-10) for t in trends)
    assert all(math.isclose(t["slope"], 2.0, rel_tol=1e-9) for t in trends)

    ancova = _source_adjusted_trend(xs_s, ys_s, src, 2)
    assert ancova is not None
    assert math.isclose(ancova["partial_r"], 1.0, abs_tol=1e-10)
    assert math.isclose(ancova["common_slope"], 2.0, rel_tol=1e-9)

    # High-offset quadratic polynomial (centered QR avoids ill-conditioned Vandermonde).
    xq = 1e6 + np.arange(25, dtype=np.float64)
    yq = 3.0 * (xq - 1e6) ** 2 - 4.0 * (xq - 1e6) + 7.0
    fit = fit_bivariate_models(xq, yq)
    quad = fit["models"]["polynomial_quadratic"]
    assert quad["available"] is True
    assert quad["r_squared"] > 0.999999
    assert fit["recommended_model"] in ("polynomial_quadratic", "polynomial_cubic")
    assert fit["nonlinearity_detected"] is True
    _assert_json_finite(fit)


# --------------------------------------------------------------- Bivariate models vs SciPy oracle


def test_bivariate_models_against_scipy_and_dose_response() -> None:
    scipy_stats = pytest.importorskip("scipy.stats")
    rng = np.random.default_rng(42)

    # 1. OLS linear exact parity with scipy.stats.linregress.
    x = np.linspace(1.0, 20.0, 40)
    y = 2.5 * x - 3.0 + rng.normal(0.0, 1.2, size=x.size)
    fit = fit_bivariate_models(x, y)
    ols = fit["models"]["ols_linear"]
    ref = scipy_stats.linregress(x, y)
    assert math.isclose(ols["slope"], ref.slope, rel_tol=1e-5, abs_tol=1e-5)
    assert math.isclose(ols["intercept"], ref.intercept, rel_tol=1e-5, abs_tol=1e-5)
    assert math.isclose(ols["r"], ref.rvalue, rel_tol=1e-4, abs_tol=1e-4)
    assert math.isclose(ols["r_squared"], ref.rvalue**2, rel_tol=1e-4, abs_tol=1e-4)
    assert math.isclose(ols["p_value"], ref.pvalue, rel_tol=1e-3, abs_tol=1e-5)
    assert math.isclose(ols["slope_se"], ref.stderr, rel_tol=1e-5, abs_tol=1e-5)
    assert len(ols["curve"]["ci95_low"]) == len(ols["curve"]["x"])
    _assert_json_finite(fit)

    # 2. Theil-Sen robustness against a 1000x gross Y outlier.
    x_ts = np.arange(1.0, 26.0)
    y_ts = 2.0 * x_ts + 5.0
    y_ts_corrupt = y_ts.copy()
    y_ts_corrupt[-1] += 10_000.0
    fit_ts = fit_bivariate_models(x_ts, y_ts_corrupt)
    ts = fit_ts["models"]["theil_sen_robust"]
    ref_ts = scipy_stats.theilslopes(y_ts_corrupt, x_ts)
    assert math.isclose(ts["slope"], float(ref_ts.slope), rel_tol=1e-5, abs_tol=1e-5)
    assert abs(ts["slope"] - 2.0) < 0.05
    assert abs(fit_ts["models"]["ols_linear"]["slope"] - 2.0) > 50.0

    # 3. 4PL dose-response EC50 recovery on noisy sigmoid + withholding on flat noise.
    doses = np.geomspace(0.5, 5000.0, 32)
    true_ec50 = 50.0
    true_hill = 1.6
    y_sig = 10.0 + (110.0 - 10.0) / (1.0 + (doses / true_ec50) ** true_hill)
    y_sig_noisy = y_sig + rng.normal(0.0, 1.5, size=doses.size)
    fit_4pl = fit_bivariate_models(doses, y_sig_noisy)
    m4 = fit_4pl["models"]["four_param_logistic"]
    assert m4["available"] is True
    assert m4["converged"] is True
    assert 40.0 <= m4["ec50"] <= 62.0
    assert m4["r_squared"] > 0.98
    assert fit_4pl["recommended_model"] == "four_param_logistic"

    # Non-sigmoidal random noise must withhold 4PL rather than hallucinating EC50.
    y_noise = rng.normal(50.0, 10.0, size=doses.size)
    fit_noise = fit_bivariate_models(doses, y_noise)
    m4_bad = fit_noise["models"].get("four_param_logistic")
    if m4_bad is not None:
        assert m4_bad["available"] is False
        assert m4_bad["converged"] is False

    # 4. LOWESS tracks sinusoidal wave far better than linear OLS.
    xw = np.linspace(0.0, 2.0 * math.pi, 60)
    yw = np.sin(xw) + rng.normal(0.0, 0.05, size=xw.size)
    fit_w = fit_bivariate_models(xw, yw)
    assert fit_w["models"]["lowess"]["r_squared"] > 0.92
    assert fit_w["models"]["ols_linear"]["r_squared"] < 0.70


# --------------------------------------------------------------- Group inference & M1/M3/M4 checks


def test_group_inference_against_scipy_and_m1_m3_m4_invariants() -> None:
    scipy_stats = pytest.importorskip("scipy.stats")

    # M1 sample SD invariant ([2, 4, 6] -> sample SD = 2.0 in both catalog and stats_models).
    ws = FabricWorkspace(":memory:")
    try:
        ds = ws.add_dataset_bytes(
            b"grp,val\nA,2\nA,4\nA,6\nB,10\nB,12\nB,14\n", source_name="sd.csv"
        )[0]
        val_attr = next(a for a in ds.attributes if a.column_name == "val")
        assert val_attr.numeric_summary is not None
        expected_sd = float(np.std([2, 4, 6, 10, 12, 14], ddof=1))
        assert math.isclose(val_attr.numeric_summary.stddev, expected_sd, rel_tol=1e-5)
    finally:
        ws.close()

    # 2-group Welch t & Mann-Whitney U with ties vs SciPy.
    g_a = np.array([10.2, 11.4, 10.8, 12.1, 11.4, 9.9, 10.5, 11.0])
    g_b = np.array([15.0, 16.2, 14.8, 17.5, 16.2, 15.9, 18.1, 14.5, 16.8])
    vals2 = np.concatenate([g_a, g_b])
    codes2 = np.array([0] * g_a.size + [1] * g_b.size, dtype=np.int32)
    res2 = compare_groups_models(vals2, codes2, ["Control", "Treated"])

    wt = res2["tests"]["welch_t"]
    ref_t = scipy_stats.ttest_ind(g_a, g_b, equal_var=False)
    assert math.isclose(wt["t_stat"], float(ref_t.statistic), rel_tol=1e-4, abs_tol=1e-4)
    assert math.isclose(wt["p_value"], float(ref_t.pvalue), rel_tol=1e-3, abs_tol=1e-5)

    mw = res2["tests"]["mann_whitney_u"]
    ref_mw = scipy_stats.mannwhitneyu(g_a, g_b, alternative="two-sided", method="asymptotic")
    assert math.isclose(mw["u_stat"], float(ref_mw.statistic), rel_tol=1e-4, abs_tol=1e-4)
    assert math.isclose(mw["p_value"], float(ref_mw.pvalue), rel_tol=1e-3, abs_tol=1e-4)
    _assert_json_finite(res2)

    # 3-group ANOVA, Welch ANOVA, Kruskal-Wallis, Holm-Bonferroni post-hoc & M3 violin gating.
    c0 = np.array([2.0, 4.0, 6.0])  # n=3 -> M3 requires violin_profile is None, sample SD = 2.0
    c1 = np.array([5.0, 5.0, 5.0, 5.0, 5.0])  # constant -> M3 requires violin_profile is None
    c2 = np.array([14.0, 15.2, 16.1, 13.8, 17.4, 15.5, 14.9])
    vals3 = np.concatenate([c0, c1, c2])
    codes3 = np.array([0] * c0.size + [1] * c1.size + [2] * c2.size, dtype=np.int32)
    res3 = compare_groups_models(vals3, codes3, ["Small", "Const", "High"])

    grp_map = {g["group"]: g for g in res3["groups"]}
    assert math.isclose(grp_map["Small"]["sd"], 2.0, abs_tol=1e-9)
    assert grp_map["Small"]["violin_profile"] is None
    assert grp_map["Const"]["violin_profile"] is None
    assert grp_map["High"]["violin_profile"] is not None
    assert len(grp_map["High"]["violin_profile"]["values"]) == 15

    # Compare 3 varying groups against SciPy f_oneway and kruskal.
    v1 = np.array([5.1, 5.4, 4.9, 5.8, 5.2, 5.0])
    v2 = np.array([8.2, 9.5, 7.8, 10.1, 8.9, 9.0, 8.4])
    v3 = np.array([14.0, 18.5, 11.2, 16.8, 19.2, 12.5])
    res_k = compare_groups_models(
        np.concatenate([v1, v2, v3]),
        np.array([0] * v1.size + [1] * v2.size + [2] * v3.size, dtype=np.int32),
        ["Low", "Mid", "High"],
    )
    ref_f = scipy_stats.f_oneway(v1, v2, v3)
    ref_kw = scipy_stats.kruskal(v1, v2, v3)
    assert math.isclose(
        res_k["tests"]["anova_one_way"]["f_stat"], float(ref_f.statistic), rel_tol=1e-4
    )
    assert math.isclose(
        res_k["tests"]["anova_one_way"]["p_value"], float(ref_f.pvalue), rel_tol=1e-3, abs_tol=1e-5
    )
    assert math.isclose(
        res_k["tests"]["kruskal_wallis"]["h_stat"], float(ref_kw.statistic), rel_tol=1e-4
    )
    assert math.isclose(
        res_k["tests"]["kruskal_wallis"]["p_value"],
        float(ref_kw.pvalue),
        rel_tol=1e-3,
        abs_tol=1e-5,
    )
    assert "welch_anova" in res_k["tests"]
    assert res_k["assumptions"]["heteroscedastic_flag"] is True
    # Holm-Bonferroni adjusted p-values must be monotonic non-decreasing in [0, 1] and >= raw p.
    ph = res_k["post_hoc"]
    assert len(ph) == 3
    p_holms = [row["p_holm"] for row in ph]
    assert p_holms == sorted(p_holms)
    assert all(0.0 <= row["p_holm"] <= 1.0 and row["p_holm"] >= row["welch_p"] - 1e-6 for row in ph)
    _assert_json_finite(res_k)


def test_kaplan_meier_hand_worked_and_pca_against_eigh() -> None:
    # M4 hand-worked Kaplan-Meier with tied events and right-censoring:
    # Times: 2 (event), 2 (event), 3 (censored), 5 (event), 7 (censored), 10 (event)
    # t=2: n=6, d=2 -> S = 4/6 = 0.666667
    # t=3: n=4, d=0, c=1 -> S = 0.666667
    # t=5: n=3, d=1 -> S = (4/6)*(2/3) = 4/9 = 0.444444 (median survival = 5.0)
    # t=7: n=2, d=0, c=1 -> S = 4/9
    # t=10: n=1, d=1 -> S = 0.0
    km = kaplan_meier_curve(
        np.array([2.0, 2.0, 3.0, 5.0, 7.0, 10.0]),
        np.array([1, 1, 0, 1, 0, 1]),
    )
    assert km["n_obs"] == 6
    assert km["n_events"] == 4
    assert km["n_right_censored"] == 2
    assert math.isclose(km["median_survival"], 5.0)
    by_t = {p["t"]: p for p in km["points"]}
    assert math.isclose(by_t[2.0]["survival"], 4.0 / 6.0, rel_tol=1e-5)
    assert math.isclose(by_t[5.0]["survival"], 4.0 / 9.0, rel_tol=1e-5)
    assert math.isclose(by_t[10.0]["survival"], 0.0, abs_tol=1e-9)
    # Verify Greenwood SE at t=2: S * sqrt(2 / (6*4)) = (2/3) * sqrt(1/12)
    se2 = (4.0 / 6.0) * math.sqrt(2.0 / 24.0)
    assert math.isclose(
        by_t[2.0]["surv_ci95_low"], max(0.0, 4.0 / 6.0 - 1.959964 * se2), abs_tol=1e-4
    )
    _assert_json_finite(km)

    # Univariate distribution parser handles <LOD left-censoring and >100 / 120+ right-censoring.
    dist = analyze_univariate_distribution(
        ["<0.5", "10", "20", "30", ">50", "60+", "25", "22", "28", "35", "18", "40"],
        is_text_censored=True,
    )
    assert dist["n_left_censored"] == 1
    assert dist["n_right_censored"] == 2
    assert dist["has_right_censoring"] is True
    assert dist["km_curve"]["n_right_censored"] == 2
    assert dist["normality_p"] is not None
    _assert_json_finite(dist)

    # PCA eigenvalues and explained variance ratios match np.linalg.eigh(np.corrcoef(...)).
    rng = np.random.default_rng(7)
    base = rng.normal(0.0, 1.0, size=50)
    m1 = 2.0 * base + rng.normal(0.0, 0.2, size=50)
    m2 = -1.5 * base + rng.normal(0.0, 0.3, size=50)
    m3 = rng.normal(10.0, 2.0, size=50)
    m4 = 0.7 * m3 + 0.5 * base + rng.normal(0.0, 0.2, size=50)
    mat = np.column_stack([m1, m2, m3, m4])
    pca = compute_pca_biplot(
        mat,
        np.isfinite(mat),
        ["m1", "m2", "m3", "m4"],
        ["M1", "M2", "M3", "M4"],
    )
    assert pca["available"] is True
    corr = np.corrcoef(mat, rowvar=False)
    ref_eigs = np.sort(np.linalg.eigvalsh(corr))[::-1]
    ref_ratios = ref_eigs / ref_eigs.sum()
    for k in range(3):
        assert math.isclose(pca["eigenvalues"][k], float(ref_eigs[k]), rel_tol=1e-3, abs_tol=1e-3)
        assert math.isclose(
            pca["explained_variance_ratio"][k], float(ref_ratios[k]), rel_tol=1e-3, abs_tol=1e-3
        )
    _assert_json_finite(pca)


# ------------------------------------------------------------ Adversarial & degenerate fuzzing


def test_adversarial_degenerate_datasets_and_wide_link_edge_cases() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        # 1. Edge cases: n=1, n=2, all-NULL, all-zero, constant, 100% <LOD, extreme 1e120/1e-120.
        cases = {
            "tiny_1.csv": b"id,grp,x,y,t\n1,A,5.0,10.0,2024\n",
            "tiny_2.csv": b"id,grp,x,y,t\n1,A,0,0,2024\n2,B,0,0,2025\n",
            "all_null.csv": b"id,grp,x,y\n1,,,\n2,,,\n3,,,\n",
            "const_vals.csv": b"id,grp,x,y,z\n1,A,7,7,7\n2,A,7,7,7\n3,B,7,7,7\n4,B,7,7,7\n",
            "all_lod.csv": b"id,grp,assay\n1,A,<LOD\n2,A,<0.5\n3,B,ND\n4,B,<LOD\n",
            "extreme_scale.csv": (
                b"id,grp,x,y,z\n"
                b"1,A,1e120,1e-120,10\n2,A,2e120,2e-120,20\n"
                b"3,B,3e120,3e-120,30\n4,B,4e120,4e-120,40\n5,B,5e120,5e-120,50\n"
            ),
        }
        for name, raw in cases.items():
            ds = mw.workspace.add_dataset_bytes(raw, source_name=name)[0]
            vis = compute_visibility_payload(mw.workspace, ds.dataset_id, row_limit=1500)
            _assert_json_finite(vis)
            cols = [a.column_name for a in ds.attributes]
            for mode in ("scatter", "grouped", "categorical", "pca", "distribution"):
                if mode == "pca":
                    payload = compute_target_model_payload(mw.workspace, ds.dataset_id, mode="pca")
                elif mode == "distribution":
                    payload = compute_target_model_payload(
                        mw.workspace, ds.dataset_id, mode="distribution", x_col=cols[-1]
                    )
                else:
                    if len(cols) < 2:
                        continue
                    payload = compute_target_model_payload(
                        mw.workspace, ds.dataset_id, mode=mode, x_col=cols[1], y_col=cols[-1]
                    )
                _assert_json_finite(payload)

        # 2. >70-column right table: right join key must be prioritized before 64-col scan cap.
        mw.workspace.add_dataset_bytes(
            b"pid,left_val\nP1,10\nP2,20\nP3,30\nP4,40\n",
            source_name="left_narrow.csv",
        )
        wide_cols = [f"c{i:02d}" for i in range(72)] + ["pid"]
        wide_lines = [",".join(wide_cols)]
        for pid in ["P1", "P2"]:
            vals = ["" for _ in range(72)] + [pid]
            wide_lines.append(",".join(vals))
        mw.workspace.add_dataset_bytes(
            ("\n".join(wide_lines) + "\n").encode("utf-8"),
            source_name="right_wide73.csv",
        )
        r_lw = mw.dispatch(
            "POST",
            "/api/views/link",
            {"Content-Type": "application/json"},
            json.dumps(
                {
                    "left_id": "left_narrow",
                    "right_id": "right_wide73",
                    "left_keys": ["pid"],
                    "right_keys": ["pid"],
                    "title": "wide_link",
                }
            ).encode("utf-8"),
        )
        assert r_lw.status == 201
        link_wide_id = json.loads(r_lw.body.decode("utf-8"))["descriptor"]["target_id"]
        vis_wide = compute_visibility_payload(mw.workspace, link_wide_id, row_limit=1500)
        _assert_json_finite(vis_wide)
        ld = vis_wide["linkage_diagnostics"]
        # P1 and P2 matched (despite 72 NULL right cols); P3 & P4 unmatched.
        assert ld["diagnostics"]["left_matched_rows"] == 2
        assert ld["diagnostics"]["left_unmatched_rows"] == 2
        assert len(ld["attrition_checks"]) == 1
        assert ld["attrition_checks"][0]["matched"]["n"] == 2
        assert ld["attrition_checks"][0]["unmatched"]["n"] == 2

        # 3. 15 seeded random multi-column datasets exercised across all 6 /model modes.
        for seed in range(15):
            rng = np.random.default_rng(1000 + seed)
            n = int(rng.integers(6, 45))
            lines = ["id,grp,cat2,yr,m1,m2,m3"]
            for i in range(n):
                grp = ["G1", "G2", "G3"][int(rng.integers(0, 3))]
                cat2 = ["C1", "C2"][int(rng.integers(0, 2))]
                yr = str(2020 + int(rng.integers(0, 5)))
                m1 = "" if rng.random() < 0.1 else f"{rng.normal(10, 3):.3f}"
                m2 = "<0.1" if rng.random() < 0.08 else f"{rng.uniform(0.5, 50):.3f}"
                m3 = f"{rng.normal(0, 1):.3f}"
                lines.append(f"ID{i:03d},{grp},{cat2},{yr},{m1},{m2},{m3}")
            ds_r = mw.workspace.add_dataset_bytes(
                ("\n".join(lines) + "\n").encode("utf-8"),
                source_name=f"fuzz_{seed}.csv",
            )[0]
            for mode, kw in [
                ("scatter", {"x_col": "m1", "y_col": "m3", "group_col": "grp"}),
                ("grouped", {"x_col": "grp", "y_col": "m1"}),
                ("temporal", {"x_col": "yr", "y_col": "m3", "group_col": "cat2"}),
                ("categorical", {"x_col": "grp", "y_col": "cat2"}),
                ("pca", {"group_col": "grp"}),
                ("distribution", {"x_col": "m2"}),
            ]:
                resp = compute_target_model_payload(mw.workspace, ds_r.dataset_id, mode=mode, **kw)
                _assert_json_finite(resp)
    finally:
        mw.close()


# --------------------------------------------------------------- Latency guard (10k x 25 <= 120ms)


def test_visibility_10k_by_25_latency_stays_under_120ms() -> None:
    rng = np.random.default_rng(2026)
    n_rows = 10_000
    n_meas = 23
    header = ["sample_id", "cohort"] + [f"m{i:02d}" for i in range(n_meas)]
    cohorts = np.where(rng.random(n_rows) < 0.5, "A", "B")
    mat = rng.normal(0.0, 1.0, size=(n_rows, n_meas))
    lines = [",".join(header)]
    for i in range(n_rows):
        row_vals = [f"S{i:05d}", str(cohorts[i])] + [f"{mat[i, j]:.3f}" for j in range(n_meas)]
        lines.append(",".join(row_vals))
    raw_csv = ("\n".join(lines) + "\n").encode("utf-8")

    ws = FabricWorkspace(":memory:")
    try:
        ds = ws.add_dataset_bytes(raw_csv, source_name="perf_10k_25.csv")[0]
        # Warm once, then measure median of 3 runs.
        compute_visibility_payload(ws, ds.dataset_id, row_limit=1500)
        times_ms = []
        for _ in range(3):
            t0 = time.perf_counter()
            payload = compute_visibility_payload(ws, ds.dataset_id, row_limit=1500)
            times_ms.append((time.perf_counter() - t0) * 1000.0)
            _assert_json_finite(payload)
        median_ms = sorted(times_ms)[1]
        assert median_ms < 120.0, f"/visibility 10k x 25 regressed to {median_ms:.1f} ms"
    finally:
        ws.close()
