"""End-to-end tests for LabBoard's local HTTP middleware, multipart uploads, and monochrome GUI."""

from __future__ import annotations

import gzip
import http.client
import json
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from labboard_fabric import LabBoardMiddleware, create_server
from labboard_fabric.server import STATIC_DIR

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
_HEX_COLOR_RE = re.compile(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b")
_APPROVED_COLOR_TOKEN_RE = re.compile(
    r"^\s*--(?:accent-(?:blue|red|yellow|yellow-fill)|series-[1-6])-(?:light|dark)\s*:"
)
_BW_TOKEN_RE = re.compile(r"^\s*--bw-[a-z-]+\s*:")
_INLINE_HANDLER_RE = re.compile(
    r"\bon(?:click|change|input|submit|keydown|load)\s*=", re.IGNORECASE
)


def _encode_multipart(
    fields: list[tuple[str, str]],
    files: list[tuple[str, str, bytes, str]],
    boundary: str = "----LabBoardTestBoundary7MA4YWxkTrZu0gW",
) -> tuple[str, bytes]:
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    for field_name, filename, content, content_type in files:
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n".encode()
        )
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return f"multipart/form-data; boundary={boundary}", b"".join(chunks)


def _dispatch_json_post(
    mw: LabBoardMiddleware,
    path: str,
    payload: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    resp = mw.dispatch(
        "POST",
        path,
        {"Content-Type": "application/json"},
        json.dumps(payload).encode(),
    )
    return resp.status, json.loads(resp.body.decode("utf-8"))


def test_static_frontend_security_accessibility_and_monochrome_invariants() -> None:
    html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    css_text = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
    js_text = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

    # HTML accessibility, layout simplification, and color-scheme invariants.
    assert '<meta name="color-scheme" content="light dark">' in html_text
    assert html_text.count("<h1") == 1
    assert html_text.count("<main") == 1
    assert 'role="tablist"' in html_text
    assert 'hidden="until-found"' in html_text
    assert not _INLINE_HANDLER_RE.search(html_text)

    # Removed clutter strings from header, footer, [00], and [03].
    assert "Local-first ingestion" not in html_text
    assert "STRICT SCIENTIFIC BOUNDARY" not in html_text
    assert "CSV &middot; TSV &middot; XLSX/XLSM" not in html_text
    assert "UNIT-GATED" not in html_text
    assert "M:N FAN-OUT BLOCKED BY DEFAULT" not in html_text
    assert 'id="btn-choose-files"' in html_text
    assert 'id="btn-upload-submit"' not in html_text
    assert 'id="assoc-readout"' not in html_text
    assert 'class="logs-hint"' not in html_text
    # New advanced modeling & graphing controls present with accessible semantic hooks.
    for new_id in (
        "mode-pca",
        "assoc-trend-model",
        "assoc-error-mode",
        "btn-toggle-residuals",
        "btn-toggle-density",
        "btn-toggle-derivative",
        "btn-toggle-heatmap",
        "assoc-inference-strip",
        "assoc-posthoc-table",
        "btn-dist-hist",
        "btn-dist-ecdf",
        "tab-dashboard",
        "panel-dashboard",
        "dashboard-grid",
        "btn-add-assoc-module",
        "btn-add-dist-module",
        "dist-summary-table",
    ):
        assert f'id="{new_id}"' in html_text
    # Ensure every HTML id attribute in index.html is unique.
    html_ids = re.findall(r'\bid="([^"]+)"', html_text)
    assert len(html_ids) == len(set(html_ids)), "Duplicate id attributes found in index.html"
    assert "Theme: Dark" in html_text
    assert "Theme: Terminal" not in js_text
    assert "Theme: Auto" not in html_text
    assert "Theme: Auto" not in js_text
    # Ensure .visually-hidden never pops out on :focus-within/:active (which broke #file-input).
    assert ".visually-hidden:where(:not(:focus-within" not in css_text

    # Single collapsible bottom Logs & Diagnostics drawer replaces scattered banners/warning boxes.
    assert 'id="logs-drawer"' in html_text
    for removed_id in ("status-banner", "error-banner", "dist-warnings", "schema-warnings-host"):
        assert f'id="{removed_id}"' not in html_text

    # [02] and [04] table captions are visually hidden for screen readers only.
    assert 'id="schema-table-caption" class="visually-hidden"' in html_text
    assert 'id="rows-table-caption" class="visually-hidden"' in html_text

    # Critical CSS [hidden] rule prevents display: flex from overriding hidden panels.
    assert '[hidden]:not([hidden="until-found"])' in css_text
    assert "display: none !important;" in css_text

    # Zero external network URLs (only standard W3C SVG XML namespace permitted).
    for asset_text in (html_text, css_text, js_text):
        assert "https://" not in asset_text
        http_urls = re.findall(r"http://[^\s\"')]+", asset_text)
        assert all(u == "http://www.w3.org/2000/svg" for u in http_urls)

    # Blocking loading modal: native <dialog> with closedby="none", <progress>, and Cancel button.
    assert re.search(r'<dialog id="loading-modal"[^>]*\bclosedby="none"', html_text)
    assert '<progress id="loading-progress"' in html_text
    assert 'id="btn-loading-cancel"' in html_text
    assert "/api/operations/cancel" in js_text
    assert 'role="dialog"' not in html_text
    assert "aria-modal" not in html_text
    assert ".showModal()" in js_text
    assert "innerHTML" not in js_text
    assert "eval(" not in js_text

    # Monochrome structural base: every --bw-* hex color has R == G == B.
    # Primary colors appear only inside the approved visual-aid tokens (light and dark).
    bw_tokens: dict[str, int] = {}
    approved_tokens: dict[str, int] = {}
    for line in css_text.splitlines():
        hexes = _HEX_COLOR_RE.findall(line)
        if _BW_TOKEN_RE.match(line):
            assert len(hexes) == 1, f"Expected one hex per --bw token: {line.strip()}"
            bw_tokens[line.split(":")[0].strip()] = 1
        elif _APPROVED_COLOR_TOKEN_RE.match(line):
            assert len(hexes) == 1, f"Expected one hex per accent token: {line.strip()}"
            approved_tokens[line.split(":")[0].strip()] = 1
        else:
            assert not hexes, f"Hex color outside approved tokens: {line.strip()}"
            continue
        hex_val = hexes[0]
        if len(hex_val) == 3:
            r, g, b = hex_val[0], hex_val[1], hex_val[2]
        else:
            r, g, b = hex_val[0:2], hex_val[2:4], hex_val[4:6]
        if line.strip().startswith("--bw-"):
            assert r.lower() == g.lower() == b.lower(), f"Non-monochrome {line.strip()}"
    assert bw_tokens, "Expected monochrome --bw-* tokens in styles.css"
    for theme in ("light", "dark"):
        for name in ("accent-blue", "accent-red", "accent-yellow", "accent-yellow-fill"):
            assert f"--{name}-{theme}" in approved_tokens
        for idx in range(4, 7):
            assert f"--series-{idx}-{theme}" in approved_tokens
        assert any(k.startswith("--bw-") and k.endswith(f"-{theme}") for k in bw_tokens)
    for idx in (1, 2, 3):
        assert f"--series-{idx}" in css_text

    # Verify JS parses cleanly with Node when installed.
    node_bin = shutil.which("node")
    if node_bin:
        check = subprocess.run(
            [node_bin, "--check", str(STATIC_DIR / "app.js")],
            capture_output=True,
            text=True,
        )
        assert check.returncode == 0, check.stderr


def test_static_serving_csp_and_path_traversal_guard() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        resp = mw.dispatch("GET", "/", {})
        hdrs = {k.lower(): v for k, v in resp.headers.items()}
        assert resp.status == 200
        assert "text/html" in hdrs["content-type"]
        assert hdrs["cache-control"] == "no-store"
        assert "connect-src 'self'" in hdrs["content-security-policy"]
        assert hdrs["x-content-type-options"] == "nosniff"
        assert b'<h1 id="main-heading" tabindex="-1">LABBOARD' in resp.body

        for asset, expected_mime in (
            ("/static/styles.css", "text/css"),
            ("/static/app.js", "text/javascript"),
        ):
            r = mw.dispatch("GET", asset, {})
            r_hdrs = {k.lower(): v for k, v in r.headers.items()}
            assert r.status == 200
            assert expected_mime in r_hdrs["content-type"]
            assert len(r.body) > 100

        # Path traversal attempt must return 404.
        bad = mw.dispatch("GET", "/static/../server.py", {})
        assert bad.status == 404

        health_resp = mw.dispatch("GET", "/api/health", {})
        assert health_resp.status == 200
        health = json.loads(health_resp.body.decode("utf-8"))
        assert health["status"] == "ok"
        assert ".csv.gz" in health["supported_extensions"]
    finally:
        mw.close()


def test_multipart_multi_format_upload_auto_sidecar_and_xlsx_all_sheets() -> None:
    siemens_bytes = (FIXTURES_DIR / "siemens_mri.csv").read_bytes()
    ge_bytes = (FIXTURES_DIR / "ge_mri.json").read_bytes()
    ge_sidecar_bytes = (FIXTURES_DIR / "ge_mri_sidecar.json").read_bytes()
    sensor_gz = gzip.compress((FIXTURES_DIR / "sensor_edge_cases.tsv").read_bytes(), mtime=0)
    xlsx_bytes = (FIXTURES_DIR / "clinical_cohort.xlsx").read_bytes()

    ctype, multipart_body = _encode_multipart(
        fields=[("all_sheets", "true")],
        files=[
            ("files", "siemens_mri.csv", siemens_bytes, "text/csv"),
            ("files", "ge_mri.json", ge_bytes, "application/json"),
            ("files", "ge_mri_sidecar.json", ge_sidecar_bytes, "application/json"),
            ("files", "sensor_edge_cases.tsv.gz", sensor_gz, "application/gzip"),
            (
                "files",
                "clinical_cohort.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        ],
    )

    mw = LabBoardMiddleware(":memory:")
    try:
        resp = mw.dispatch(
            "POST",
            "/api/datasets/upload",
            {"Content-Type": ctype},
            multipart_body,
        )
        assert resp.status == 201
        data = json.loads(resp.body.decode("utf-8"))

        # 5 datasets registered: siemens_mri, ge_mri (paired sidecar), sensor_edge_cases,
        # plus 2 sheets from clinical_cohort.xlsx.
        names = [d["name"] for d in data["ingested"]]
        assert len(names) == 5
        assert data["paired_sidecars"] == [
            {"data_file": "ge_mri.json", "sidecar_file": "ge_mri_sidecar.json"}
        ]
        assert len(data["metrics"]) == 4

        by_name = {d["name"]: d for d in data["ingested"]}
        ge_ds = by_name["ge_mri"]
        assert ge_ds["sidecar_metadata"]["Manufacturer"] == "GE Medical Systems"
        ge_tr = next(a for a in ge_ds["attributes"] if a["original_name"] == "acq.tr")
        assert ge_tr["unit_hint"]["normalized_unit"] == "s"

        sensor_ds = by_name["sensor_edge_cases"]
        analyte = next(
            a for a in sensor_ds["attributes"] if a["original_name"] == "Analyte [ug/mL]"
        )
        assert analyte["sqlite_type"] == "TEXT"
        assert any("<LOD" in w for w in analyte["coercion_warnings"])

        # Standard BIDS same-stem sidecar (participants.tsv + participants.json) auto-pairs cleanly.
        bids_tsv = b"participant_id\tage\n001\t34\n002\t28\n"
        bids_json = json.dumps({"age": {"Units": "years", "Description": "Subject age"}}).encode()
        ctype_bids, body_bids = _encode_multipart(
            fields=[],
            files=[
                ("files", "participants.tsv", bids_tsv, "text/tab-separated-values"),
                ("files", "participants.json", bids_json, "application/json"),
            ],
        )
        resp_bids = mw.dispatch(
            "POST", "/api/datasets/upload", {"Content-Type": ctype_bids}, body_bids
        )
        assert resp_bids.status == 201
        bids_data = json.loads(resp_bids.body.decode("utf-8"))
        assert bids_data["paired_sidecars"] == [
            {"data_file": "participants.tsv", "sidecar_file": "participants.json"}
        ]
        age_attr = next(
            a for a in bids_data["ingested"][0]["attributes"] if a["column_name"] == "age"
        )
        assert age_attr["unit_hint"]["normalized_unit"] == "years"

        # Standalone sidecar upload returns a clear actionable 400 error instead of crashing.
        ctype_sc, body_sc = _encode_multipart(
            fields=[],
            files=[("files", "participants.json", bids_json, "application/json")],
        )
        resp_sc = mw.dispatch("POST", "/api/datasets/upload", {"Content-Type": ctype_sc}, body_sc)
        assert resp_sc.status == 400
        assert "sidecar" in json.loads(resp_sc.body.decode("utf-8"))["error"]["message"].lower()
    finally:
        mw.close()


def test_demo_study_visibility_associations_alignment_and_link_guards() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        status, demo_data = _dispatch_json_post(mw, "/api/datasets/demo", {})
        assert status == 201
        assert len(demo_data["ingested"]) == 3

        # Inspect site_alpha_mri visibility associations (age vs hippocampus_vol + site grouping).
        vis_resp = mw.dispatch("GET", "/api/targets/site_alpha_mri/visibility?limit=100", {})
        assert vis_resp.status == 200
        vis = json.loads(vis_resp.body.decode("utf-8"))
        assert vis["total_rows"] == 18
        assert vis["returned_rows"] == 18

        num_by_pair = {(a["x_col"], a["y_col"]): a for a in vis["numeric_associations"]}
        age_hipp = num_by_pair[("age_years", "hippocampus_vol_mm3")]
        assert age_hipp["fit_available"] is True
        assert age_hipp["n_paired"] == 17  # 1 explicit NA row excluded
        assert age_hipp["n_excluded_null"] == 1
        assert age_hipp["r"] < -0.7

        # Inspect clinical_assay grouped association (cohort vs biomarker_crp).
        clin_resp = mw.dispatch("GET", "/api/targets/clinical_assay/visibility?limit=100", {})
        assert clin_resp.status == 200
        clin_vis = json.loads(clin_resp.body.decode("utf-8"))
        top_group = clin_vis["grouped_associations"][0]
        assert top_group["group_col"] == "cohort"
        assert top_group["eta_squared"] > 0.7

        # Unit conflict guard: aligning TR (ms) with acq.tr (s) MUST return HTTP 409.
        st_conflict, conflict_data = _dispatch_json_post(
            mw,
            "/api/views/align",
            {
                "view_id": "bad_tr_align",
                "title": "Conflicting TR",
                "dataset_ids": ["site_alpha_mri", "site_beta_mri"],
                "aligned_attributes": [
                    {
                        "concept_name": "tr",
                        "sources": {"site_alpha_mri": "tr_ms", "site_beta_mri": "acq_tr"},
                    }
                ],
            },
        )
        assert st_conflict == 409
        assert conflict_data["error"]["type"] == "UnitConflictError"

        # Valid compatible vertical alignment returns HTTP 201 and is queryable via /visibility.
        st_align, align_data = _dispatch_json_post(
            mw,
            "/api/views/align",
            {
                "view_id": "all_sites_mri",
                "title": "All Sites MRI",
                "dataset_ids": ["site_alpha_mri", "site_beta_mri"],
                "aligned_attributes": [
                    {
                        "concept_name": "subject_id",
                        "sources": {
                            "site_alpha_mri": "subject_id",
                            "site_beta_mri": "subject_code",
                        },
                    },
                    {
                        "concept_name": "hippocampal_volume",
                        "sources": {
                            "site_alpha_mri": "hippocampus_vol_mm3",
                            "site_beta_mri": "hippocampal_volume",
                        },
                    },
                ],
                "include_unmapped_attributes": True,
            },
        )
        assert st_align == 201
        assert align_data["descriptor"]["row_count"] == 34

        # Preview & materialize horizontal entity link to clinical_assay.
        link_spec = {
            "view_id": "mri_plus_clinical",
            "title": "MRI + Clinical Assay",
            "left_id": "all_sites_mri",
            "right_id": "clinical_assay",
            "left_keys": ["subject_id"],
            "right_keys": ["participant_id"],
            "join_type": "left",
            "normalize_keys": True,
        }
        st_prev, prev_data = _dispatch_json_post(mw, "/api/views/link/preview", link_spec)
        assert st_prev == 200
        assert prev_data["diagnostics"]["cardinality"] == "1:1"
        assert prev_data["diagnostics"]["left_matched_rows"] == 30

        st_link, link_data = _dispatch_json_post(mw, "/api/views/link", link_spec)
        assert st_link == 201
        assert link_data["descriptor"]["row_count"] == 34

        # Paginated raw rows endpoint works on linked view.
        rows_resp = mw.dispatch("GET", "/api/targets/mri_plus_clinical/rows?limit=10&offset=5", {})
        assert rows_resp.status == 200
        rows_json = json.loads(rows_resp.body.decode("utf-8"))
        assert len(rows_json["rows"]) == 10
        assert rows_json["total_rows"] == 34

        # Reset clears ephemeral in-memory session.
        st_reset, reset_data = _dispatch_json_post(mw, "/api/workspace/reset", {"confirm": True})
        assert st_reset == 200
        assert reset_data["workspace"]["datasets"] == []
        assert reset_data["workspace"]["views"] == []
    finally:
        mw.close()


def test_demo_study_upset_alignment_and_linkage_diagnostics_through_middleware() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        assert _dispatch_json_post(mw, "/api/datasets/demo", {})[0] == 201

        # [03] UpSet: exclusive partition of the entity union; canonical IDs keep leading zeros.
        upset_resp = mw.dispatch("GET", "/api/views/upset", {})
        assert upset_resp.status == 200
        upset = json.loads(upset_resp.body.decode("utf-8"))
        assert {d["dataset_id"] for d in upset["datasets"]} == {
            "site_alpha_mri",
            "site_beta_mri",
            "clinical_assay",
        }
        assert sum(i["count"] for i in upset["intersections"]) == upset["total_union_entities"]
        sample_ids = {e for i in upset["intersections"] for e in i["sample_entities"]}
        assert "0001" in sample_ids

        # Aligned view: per-source lanes and schema matrix keep machine-exclusive columns visible.
        st_align, _ = _dispatch_json_post(
            mw,
            "/api/views/align",
            {
                "view_id": "all_sites_mri",
                "title": "All Sites MRI",
                "dataset_ids": ["site_alpha_mri", "site_beta_mri"],
                "aligned_attributes": [
                    {
                        "concept_name": "subject_id",
                        "sources": {
                            "site_alpha_mri": "subject_id",
                            "site_beta_mri": "subject_code",
                        },
                    },
                    {
                        "concept_name": "hippocampal_volume",
                        "sources": {
                            "site_alpha_mri": "hippocampus_vol_mm3",
                            "site_beta_mri": "hippocampal_volume",
                        },
                    },
                ],
                "include_unmapped_attributes": True,
            },
        )
        assert st_align == 201
        aligned = json.loads(
            mw.dispatch("GET", "/api/targets/all_sites_mri/visibility?limit=50", {}).body
        )
        align_diag = aligned["alignment_diagnostics"]
        assert {"sources", "schema_matrix", "per_measure_sources"} <= set(align_diag)
        sm = align_diag["schema_matrix"]
        assert all(d["row_count"] > 0 for d in sm["datasets"])
        assert all(r.get("concept_name") for r in sm["rows"])
        excl_flags = [bool(r["is_exclusive"]) for r in sm["rows"]]
        assert excl_flags == sorted(excl_flags)
        assert "linkage_diagnostics" not in aligned

        # Linked view: null-vs-orphan key accounting, attrition checks, and cross-link flags.
        link_spec = {
            "view_id": "mri_plus_clinical",
            "title": "MRI + Clinical Assay",
            "left_id": "all_sites_mri",
            "right_id": "clinical_assay",
            "left_keys": ["subject_id"],
            "right_keys": ["participant_id"],
            "join_type": "left",
            "normalize_keys": True,
        }
        assert _dispatch_json_post(mw, "/api/views/link", link_spec)[0] == 201
        linked = json.loads(
            mw.dispatch("GET", "/api/targets/mri_plus_clinical/visibility?limit=50", {}).body
        )
        link_diag = linked["linkage_diagnostics"]
        diag = link_diag["diagnostics"]
        assert diag["left_null_key_rows"] == 0
        assert diag["left_non_null_unmatched_rows"] == diag["left_unmatched_rows"] == 4
        assert diag["row_multiplier"] == 1.0
        assert sum(diag["key_match_breakdown"].values()) == diag["left_matched_rows"] == 30
        shown_cross = sum(1 for a in linked["numeric_associations"] if a["is_cross_link"])
        assert shown_cross > 0
        # The count covers all pairs; the payload lists at most the 24 strongest.
        assert link_diag["cross_link_association_count"] >= shown_cross
        assert link_diag["attrition_checks"], "Expected matched-vs-unmatched attrition checks"
        for check in link_diag["attrition_checks"]:
            assert check["matched"]["n"] + check["unmatched"]["n"] > 0
    finally:
        mw.close()


def test_many_to_many_guard_constant_predictor_upload_limits_and_file_reset(
    tmp_path: Path,
) -> None:
    mw = LabBoardMiddleware(":memory:", max_upload_bytes=1024)
    try:
        # 1. Payload size guard (413).
        ctype, huge_body = _encode_multipart(
            fields=[],
            files=[("files", "big.csv", b"a,b\n" + (b"1,2\n" * 600), "text/csv")],
        )
        r413 = mw.dispatch("POST", "/api/datasets/upload", {"Content-Type": ctype}, huge_body)
        assert r413.status == 413
        assert json.loads(r413.body.decode("utf-8"))["error"]["type"] == "PayloadTooLarge"

        # 2. Constant predictor safety + M:N LinkIntegrityError (409 with diagnostics).
        left_csv = b"id,const_x,meas_y\n001,5,10\n001,5,20\n002,5,30\n"
        right_csv = b"id,score\n001,1\n001,2\n001,3\n"
        ctype2, body2 = _encode_multipart(
            fields=[],
            files=[
                ("files", "left_dup.csv", left_csv, "text/csv"),
                ("files", "right_dup.csv", right_csv, "text/csv"),
            ],
        )
        r_up = mw.dispatch("POST", "/api/datasets/upload", {"Content-Type": ctype2}, body2)
        assert r_up.status == 201

        vis_resp = mw.dispatch("GET", "/api/targets/left_dup/visibility", {})
        assert vis_resp.status == 200
        vis_json = json.loads(vis_resp.body.decode("utf-8"))
        assert vis_json["numeric_associations"][0]["fit_available"] is False
        assert vis_json["numeric_associations"][0]["r"] is None

        st_mn, mn_err = _dispatch_json_post(
            mw,
            "/api/views/link",
            {
                "view_id": "mn_blocked",
                "title": "Blocked M:N",
                "left_id": "left_dup",
                "right_id": "right_dup",
                "left_keys": ["id"],
                "right_keys": ["id"],
                "allow_many_to_many": False,
            },
        )
        assert st_mn == 409
        assert mn_err["error"]["type"] == "LinkIntegrityError"
        assert mn_err["error"]["diagnostics"]["cardinality"] == "M:N"
        assert mn_err["error"]["diagnostics"]["fan_out_detected"] is True
    finally:
        mw.close()

    # 3. File-backed SQLite workspace refuses reset without confirm=true.
    db_file = tmp_path / "persisted.sqlite"
    file_mw = LabBoardMiddleware(db_file)
    try:
        st_no_confirm, err_no_confirm = _dispatch_json_post(file_mw, "/api/workspace/reset", {})
        assert st_no_confirm == 400
        assert err_no_confirm["error"]["type"] == "ResetConfirmationRequired"
    finally:
        file_mw.close()


def test_full_dataset_visibility_analytics_spearman_temporal_categorical_and_censored() -> None:
    """Verify full-dataset stats, Spearman rho, log hint, temporal, categorical, and <LOD."""
    mw = LabBoardMiddleware(":memory:")
    try:
        # 1. 2,400-row dataset where rows 0..1499 have a flat/weak pattern while rows 1500..2399
        # carry a strong nonlinear monotonic curve (spanning >50x) + discrete quality 3..8
        # + 14 countries with uneven counts + calendar years 1990..2009.
        lines = ["country,year,quality,gdp_per_cap,life_exp,assay_lod"]
        # Make Country_11..Country_14 much more frequent than Country_01..Country_04
        # so top-10 by count differs from alphabetical first 10.
        weighted_countries = (
            ["Country_14"] * 5
            + ["Country_13"] * 5
            + ["Country_12"] * 4
            + ["Country_11"] * 4
            + [f"Country_{i:02d}" for i in range(5, 11)] * 2
            + [f"Country_{i:02d}" for i in range(1, 5)]
        )
        for idx in range(2400):
            country = weighted_countries[idx % len(weighted_countries)]
            year = 1990 + (idx % 20)
            quality = 3 + (idx % 6)
            # Monotonic positive x spanning 100..100000 (1000x > 50x)
            if idx < 1500:
                gdp = 100.0 + (idx % 100) * 5.0
                life = 50.0 + (idx % 100) * 0.01 + quality * 2.0
            else:
                step = idx - 1499  # 1..900
                gdp = 100.0 * (1000.0 ** (step / 900.0))
                life = 45.0 + 12.0 * (step / 900.0) ** 0.35 + quality * 2.0
            assay = "<LOD" if idx % 10 == 0 else f"{(1.5 + (idx % 7) * 0.4):.2f}"
            lines.append(f"{country},{year},{quality},{gdp:.3f},{life:.3f},{assay}")

        csv_bytes = ("\n".join(lines) + "\n").encode("utf-8")
        ctype, body = _encode_multipart(
            fields=[],
            files=[("files", "broad_study.csv", csv_bytes, "text/csv")],
        )
        up = mw.dispatch("POST", "/api/datasets/upload", {"Content-Type": ctype}, body)
        assert up.status == 201

        vis_resp = mw.dispatch("GET", "/api/targets/broad_study/visibility?limit=1500", {})
        assert vis_resp.status == 200
        vis = json.loads(vis_resp.body.decode("utf-8"))

        assert vis["total_rows"] == 2400
        assert vis["returned_rows"] == 1500
        assert vis["rows_sampled"] is True

        # Exact full-dataset numeric association with Spearman rho + log X recommendation.
        num_by_pair = {(a["x_col"], a["y_col"]): a for a in vis["numeric_associations"]}
        gdp_life = num_by_pair[("gdp_per_cap", "life_exp")]
        assert gdp_life["n_paired"] == 2400
        assert gdp_life["fit_available"] is True
        assert gdp_life["spearman_rho"] is not None
        assert gdp_life["spearman_rho"] > gdp_life["r"]
        assert gdp_life["x_log_recommended"] is True

        # Discrete integer quality (3..8) appears in grouped_associations in natural order.
        grp_by_pair = {(g["group_col"], g["measure_col"]): g for g in vis["grouped_associations"]}
        qual_life = grp_by_pair[("quality", "life_exp")]
        assert [g["group"] for g in qual_life["groups"]] == ["3", "4", "5", "6", "7", "8"]
        assert qual_life["n_valid"] == 2400
        assert qual_life["groups_truncated"] is False

        # High-cardinality country (14 groups) shows top 10 by count, including Country_14 first!
        country_life = grp_by_pair[("country", "life_exp")]
        assert country_life["total_groups"] == 14
        assert country_life["n_groups"] == 10
        assert country_life["groups_truncated"] is True
        shown_countries = [g["group"] for g in country_life["groups"]]
        assert "Country_14" in shown_countries
        assert "Country_13" in shown_countries

        # Temporal trend over calendar year (1990..2009) works cleanly.
        temp_cols = {t["time_col"] for t in vis["temporal_associations"]}
        assert "year" in temp_cols

        # Full-dataset histograms include censored <LOD assay column without silent coercion.
        hists = vis["histograms"]
        assert sum(b["count"] for b in hists["gdp_per_cap"]["bins"]) == 2400
        assert hists["assay_lod"]["is_censored"] is True
        assert hists["assay_lod"]["n_censored"] == 240
        assert sum(b["count"] for b in hists["assay_lod"]["bins"]) == 2160

        # 2. Pure categorical dataset (2 dimensions, 0 measures) yields categorical_associations.
        cat_csv = (
            b"species,island\n"
            b"Adelie,Torgersen\nAdelie,Torgersen\nAdelie,Biscoe\n"
            b"Gentoo,Biscoe\nGentoo,Biscoe\nGentoo,Biscoe\n"
            b"Chinstrap,Dream\nChinstrap,Dream\n"
        )
        ctype2, body2 = _encode_multipart(
            fields=[],
            files=[("files", "cat_only.csv", cat_csv, "text/csv")],
        )
        up2 = mw.dispatch("POST", "/api/datasets/upload", {"Content-Type": ctype2}, body2)
        assert up2.status == 201
        cat_vis_resp = mw.dispatch("GET", "/api/targets/cat_only/visibility", {})
        assert cat_vis_resp.status == 200
        cat_vis = json.loads(cat_vis_resp.body.decode("utf-8"))
        assert len(cat_vis["categorical_associations"]) == 1
        ca = cat_vis["categorical_associations"][0]
        assert ca["cramers_v"] > 0.5
        assert ca["n_valid"] == 8
    finally:
        mw.close()


def test_auto_align_and_link_plan_and_materialize_endpoints() -> None:
    """Verify /api/views/align/plan, /api/views/link/plan, and 1-click auto materialization."""
    mw = LabBoardMiddleware(":memory:")
    try:
        # Upload demo study (site_alpha_mri, site_beta_mri with TR ms vs s, clinical_assay).
        st_demo, _ = _dispatch_json_post(mw, "/api/datasets/demo", {})
        assert st_demo == 201

        # 1. Plan alignment across site_alpha_mri & site_beta_mri: auto-matches compatible cols
        #    and separates TR (ms vs s) into unit_conflicts without blocking.
        st_plan, plan = _dispatch_json_post(
            mw,
            "/api/views/align/plan",
            {"dataset_ids": ["site_alpha_mri", "site_beta_mri"]},
        )
        assert st_plan == 200
        assert plan["can_materialize"] is True
        assert len(plan["unit_conflicts"]) >= 1
        assert plan["spec"]["aligned_attributes"]

        # 1-click auto align without manual view_id or aligned_attributes creates view cleanly.
        st_auto_a, auto_a = _dispatch_json_post(
            mw,
            "/api/views/align",
            {"dataset_ids": ["site_alpha_mri", "site_beta_mri"]},
        )
        assert st_auto_a == 201
        aligned_id = auto_a["descriptor"]["target_id"]
        assert auto_a["descriptor"]["row_count"] == 34

        # Second auto-align allocates a unique non-colliding view_id automatically.
        st_auto_a2, auto_a2 = _dispatch_json_post(
            mw,
            "/api/views/align",
            {"dataset_ids": ["site_alpha_mri", "site_beta_mri"]},
        )
        assert st_auto_a2 == 201
        assert auto_a2["descriptor"]["target_id"] != aligned_id

        # 2. Plan & auto-materialize link from aligned MRI view to clinical_assay.
        st_lplan, lplan = _dispatch_json_post(
            mw,
            "/api/views/link/plan",
            {"left_id": aligned_id, "right_id": "clinical_assay"},
        )
        assert st_lplan == 200
        assert lplan["diagnostics"]["cardinality"] == "1:1"
        assert lplan["diagnostics"]["left_matched_rows"] == 30
        assert lplan["summary"]

        st_auto_l, auto_l = _dispatch_json_post(
            mw,
            "/api/views/link",
            {"left_id": aligned_id, "right_id": "clinical_assay"},
        )
        assert st_auto_l == 201
        assert auto_l["descriptor"]["row_count"] == 34

        # 3. Canonical ID matching (SUB-0042 <-> 0042) & composite keys (subject_id + visit).
        left_long = (
            b"subject_code,visit,mri_score\n"
            b"SUB-0001,V1,10.5\nSUB-0001,V2,11.2\n"
            b"SUB-0002,V1,9.8\nSUB-0002,V2,10.1\n"
        )
        right_long = (
            b"participant_id,visit,assay_val\n0001,V1,4.2\n0001,V2,3.9\n0002,V1,5.1\n0002,V2,4.8\n"
        )
        ctype, body = _encode_multipart(
            fields=[],
            files=[
                ("files", "long_left.csv", left_long, "text/csv"),
                ("files", "long_right.csv", right_long, "text/csv"),
            ],
        )
        up = mw.dispatch("POST", "/api/datasets/upload", {"Content-Type": ctype}, body)
        assert up.status == 201

        st_cplan, cplan = _dispatch_json_post(
            mw,
            "/api/views/link/plan",
            {"left_id": "long_left", "right_id": "long_right"},
        )
        assert st_cplan == 200
        assert cplan["diagnostics"]["cardinality"] == "1:1"
        assert len(cplan["spec"]["left_keys"]) == 2
        assert cplan["diagnostics"]["left_matched_rows"] == 4

        st_clink, clink = _dispatch_json_post(
            mw,
            "/api/views/link",
            {"left_id": "long_left", "right_id": "long_right"},
        )
        assert st_clink == 201
        assert clink["descriptor"]["row_count"] == 4
    finally:
        mw.close()


def test_mn_cap_409_and_multithreaded_sqlite_cancel_and_reset() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        # 1. Runaway M:N Cartesian fan-out (>250,000 rows) returns HTTP 409 rapidly.
        wide_a = ("grp,va\n" + "".join(f"K,{i}\n" for i in range(600))).encode()
        wide_b = ("grp,vb\n" + "".join(f"K,{i}\n" for i in range(600))).encode()
        mw.workspace.add_dataset_bytes(wide_a, source_name="wide_a.csv")
        mw.workspace.add_dataset_bytes(wide_b, source_name="wide_b.csv")

        t0 = time.perf_counter()
        st, body = _dispatch_json_post(
            mw,
            "/api/views/link",
            {
                "left_id": "wide_a",
                "right_id": "wide_b",
                "left_keys": ["grp"],
                "right_keys": ["grp"],
                "allow_many_to_many": True,
            },
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert st == 409
        assert body["error"]["type"] == "LinkIntegrityError"
        assert "safety cap" in body["error"]["message"].lower()
        assert elapsed_ms < 500.0

        # 2. Idle cancel returns cancelled=False without arming a stray SQLite interrupt.
        st_idle, idle_body = _dispatch_json_post(mw, "/api/operations/cancel", {})
        assert st_idle == 200
        assert idle_body["cancelled"] is False
        assert mw.dispatch("GET", "/api/workspace", {}).status == 200

        # 3. Active long-running SQLite query is interrupted by POST /api/operations/cancel.
        heavy_sql = (
            "WITH RECURSIVE cnt(x) AS "
            "(SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 50000000) "
            "SELECT SUM(x) FROM cnt"
        )
        started = threading.Event()
        errors: list[Exception] = []

        def _run_heavy_query() -> None:
            try:
                with mw._locked_operation():
                    started.set()
                    mw.workspace.catalog.connection.execute(heavy_sql).fetchone()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        worker = threading.Thread(target=_run_heavy_query, daemon=True)
        worker.start()
        assert started.wait(timeout=2.0)
        time.sleep(0.05)

        t_cancel = time.perf_counter()
        st_cancel, cancel_body = _dispatch_json_post(mw, "/api/operations/cancel", {})
        worker.join(timeout=2.0)
        assert st_cancel == 200
        assert cancel_body["cancelled"] is True
        assert not worker.is_alive()
        assert (time.perf_counter() - t_cancel) < 1.5
        assert errors and isinstance(errors[0], sqlite3.OperationalError)
        assert "interrupt" in str(errors[0]).lower()
        assert mw.dispatch("GET", "/api/workspace", {}).status == 200

        # 4. POST /api/workspace/reset interrupts an active query before acquiring lock.
        started2 = threading.Event()
        errors2: list[Exception] = []

        def _run_heavy_query_2() -> None:
            try:
                with mw._locked_operation():
                    started2.set()
                    mw.workspace.catalog.connection.execute(heavy_sql).fetchone()
            except Exception as exc:  # noqa: BLE001
                errors2.append(exc)

        worker2 = threading.Thread(target=_run_heavy_query_2, daemon=True)
        worker2.start()
        assert started2.wait(timeout=2.0)
        time.sleep(0.05)

        t_reset = time.perf_counter()
        st_reset, reset_body = _dispatch_json_post(mw, "/api/workspace/reset", {"confirm": True})
        worker2.join(timeout=2.0)
        assert st_reset == 200
        assert reset_body["workspace"]["datasets"] == []
        assert not worker2.is_alive()
        assert (time.perf_counter() - t_reset) < 1.5
        assert errors2 and isinstance(errors2[0], sqlite3.OperationalError)
        assert mw.dispatch("GET", "/api/workspace", {}).status == 200
    finally:
        mw.close()


def test_live_http_server_loopback_transport() -> None:
    """Verify real ThreadingHTTPServer TCP loopback transport when sockets are allowed."""
    mw = LabBoardMiddleware(":memory:")
    try:
        server = create_server(mw, host="127.0.0.1", port=0)
    except PermissionError:
        mw.close()
        pytest.skip("TCP loopback bind blocked by sandbox")

    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            try:
                conn.request("GET", "/api/health")
            except PermissionError:
                pytest.skip("TCP loopback connect blocked by sandbox")
            resp = conn.getresponse()
            body = resp.read()
            assert resp.status == 200
            assert json.loads(body.decode("utf-8"))["status"] == "ok"

            conn2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn2.request("GET", "/")
                resp2 = conn2.getresponse()
                html = resp2.read()
                assert resp2.status == 200
                assert b'<h1 id="main-heading" tabindex="-1">LABBOARD' in html
            finally:
                conn2.close()

            ctype, up_body = _encode_multipart(
                fields=[],
                files=[("files", "wire.csv", b"id,val\n001,4.5\n002,9.0\n", "text/csv")],
            )
            conn3 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn3.request(
                    "POST",
                    "/api/datasets/upload",
                    body=up_body,
                    headers={"Content-Type": ctype},
                )
                resp3 = conn3.getresponse()
                up_json = json.loads(resp3.read().decode("utf-8"))
                assert resp3.status == 201
                assert up_json["ingested"][0]["row_count"] == 2
            finally:
                conn3.close()
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)
        mw.close()


def test_model_endpoint_all_six_modes_aligned_stratification_and_warnings() -> None:
    mw = LabBoardMiddleware(":memory:")
    try:
        # 1. Exercise all 6 modes on a dataset with groups, temporal year, <LOD, and 4 measures.
        lines = ["sample_id,cohort,batch,year,dose,response,biomarker,assay_lod"]
        for i in range(40):
            cohort = "Ctrl" if i < 20 else "Drug"
            batch = "B1" if i % 2 == 0 else "B2"
            year = 2021 + (i % 4)
            dose = round(0.5 * (1.28**i), 4)
            resp = round(10.0 + 90.0 / (1.0 + (dose / 45.0) ** 1.5) + ((i % 5) - 2) * 0.4, 3)
            bio = round((12.0 if cohort == "Ctrl" else 22.0) + (i % 6) * 0.8, 3)
            lod = "<0.2" if i % 8 == 0 else f"{round(1.0 + i * 0.3, 2)}"
            lines.append(f"S{i:03d},{cohort},{batch},{year},{dose},{resp},{bio},{lod}")
        ds = mw.workspace.add_dataset_bytes(
            ("\n".join(lines) + "\n").encode("utf-8"), source_name="assay_rich.csv"
        )[0]
        tid = ds.dataset_id

        # Scatter mode (4PL dose-response + multi-model comparison).
        r_sc = mw.dispatch("GET", f"/api/targets/{tid}/model?mode=scatter&x=dose&y=response", {})
        assert r_sc.status == 200
        d_sc = json.loads(r_sc.body.decode("utf-8"))
        assert d_sc["mode"] == "scatter"
        assert d_sc["n_paired"] == 40
        assert d_sc["models"]["four_param_logistic"]["converged"] is True
        assert "ols_linear" in d_sc["models"]
        assert "lowess" in d_sc["models"]

        # Swapped axes parity: r(x, y) == r(y, x) and slope_xy * slope_yx == r^2.
        r_xy = mw.dispatch(
            "GET", f"/api/targets/{tid}/model?mode=scatter&x=bio_none&y=response", {}
        )
        assert r_xy.status == 400
        r_ab = mw.dispatch(
            "GET", f"/api/targets/{tid}/model?mode=scatter&x=biomarker&y=response", {}
        )
        r_ba = mw.dispatch(
            "GET", f"/api/targets/{tid}/model?mode=scatter&x=response&y=biomarker", {}
        )
        assert r_ab.status == 200 and r_ba.status == 200
        ols_ab = json.loads(r_ab.body.decode("utf-8"))["models"]["ols_linear"]
        ols_ba = json.loads(r_ba.body.decode("utf-8"))["models"]["ols_linear"]
        assert abs(ols_ab["r"] - ols_ba["r"]) < 1e-4
        assert abs(ols_ab["slope"] * ols_ba["slope"] - ols_ab["r_squared"]) < 1e-3

        # Grouped mode (Welch t, Mann-Whitney U, violin profile, Holm post-hoc).
        r_gr = mw.dispatch("GET", f"/api/targets/{tid}/model?mode=grouped&x=cohort&y=biomarker", {})
        assert r_gr.status == 200
        d_gr = json.loads(r_gr.body.decode("utf-8"))
        assert "welch_t" in d_gr["tests"]
        assert "mann_whitney_u" in d_gr["tests"]
        assert d_gr["groups"][0]["violin_profile"] is not None

        # Temporal mode (95% CI + rate_of_change).
        r_tm = mw.dispatch("GET", f"/api/targets/{tid}/model?mode=temporal&x=year&y=biomarker", {})
        assert r_tm.status == 200
        d_tm = json.loads(r_tm.body.decode("utf-8"))
        assert len(d_tm["series"]) == 1
        assert any(p["rate_of_change"] is not None for p in d_tm["series"][0]["points"])

        # Categorical mode (chi2, dof, p_value, std_residuals).
        r_ct = mw.dispatch("GET", f"/api/targets/{tid}/model?mode=categorical&x=cohort&y=batch", {})
        assert r_ct.status == 200
        d_ct = json.loads(r_ct.body.decode("utf-8"))
        assert d_ct["dof"] == 1
        assert "std_residuals" in d_ct["matrix"][0]

        # PCA mode.
        r_pca = mw.dispatch("GET", f"/api/targets/{tid}/model?mode=pca&group=cohort", {})
        assert r_pca.status == 200
        d_pca = json.loads(r_pca.body.decode("utf-8"))
        assert d_pca["available"] is True
        assert len(d_pca["explained_variance_ratio"]) >= 2

        # Distribution mode (<LOD censored warning + ECDF/KM).
        r_dist = mw.dispatch("GET", f"/api/targets/{tid}/model?mode=distribution&x=assay_lod", {})
        assert r_dist.status == 200
        d_dist = json.loads(r_dist.body.decode("utf-8"))
        assert d_dist["n_left_censored"] == 5
        assert d_dist["km_curve"]["n_obs"] == 35
        r_lod_sc = mw.dispatch(
            "GET", f"/api/targets/{tid}/model?mode=scatter&x=biomarker&y=assay_lod", {}
        )
        assert r_lod_sc.status == 200
        d_lod_sc = json.loads(r_lod_sc.body.decode("utf-8"))
        assert d_lod_sc["censored_warning"] is True
        assert d_lod_sc["n_censored_excluded"] == 5

        # Invalid mode -> 400, unknown target -> 404.
        assert mw.dispatch("GET", f"/api/targets/{tid}/model?mode=bogus", {}).status == 400
        assert mw.dispatch("GET", "/api/targets/missing_id/model?mode=pca", {}).status == 404

        # 2. 3,600-row aligned union (1,600 + 2,000): stratified scatter MUST contain BOTH sources!
        s1_lines = ["sid,x_val,y_val"] + [
            f"A{i:04d},{1.0 + i * 0.01:.3f},{2.0 + i * 0.02:.3f}" for i in range(1600)
        ]
        s2_lines = ["sid,x_val,y_val"] + [
            f"B{i:04d},{50.0 + i * 0.01:.3f},{100.0 + i * 0.02:.3f}" for i in range(2000)
        ]
        ds1 = mw.workspace.add_dataset_bytes(
            ("\n".join(s1_lines) + "\n").encode(), source_name="u1.csv"
        )[0]
        ds2 = mw.workspace.add_dataset_bytes(
            ("\n".join(s2_lines) + "\n").encode(), source_name="u2.csv"
        )[0]
        st_al, al_body = _dispatch_json_post(
            mw,
            "/api/views/align",
            {"dataset_ids": [ds1.dataset_id, ds2.dataset_id], "title": "union_3600"},
        )
        assert st_al == 201
        al_id = al_body["descriptor"]["target_id"]
        r_u = mw.dispatch("GET", f"/api/targets/{al_id}/model?mode=scatter&x=x_val&y=y_val", {})
        assert r_u.status == 200
        d_u = json.loads(r_u.body.decode("utf-8"))
        assert d_u["n_paired"] == 3600
        assert d_u["density_grid"] is not None
        strata_seen = {pt[2] for pt in d_u["points"]}
        assert {0, 1}.issubset(strata_seen)

        # 3. 1:N entity link sets pseudoreplication_warning on left-only associations.
        left_1n = b"subj,age,height\nS1,30,170\nS2,40,180\nS3,50,175\nS4,60,165\n"
        right_1n = (
            b"subj,visit,score\n"
            b"S1,1,10\nS1,2,12\nS1,3,11\n"
            b"S2,1,20\nS2,2,21\n"
            b"S3,1,15\nS3,2,16\n"
            b"S4,1,25\nS4,2,24\n"
        )
        d_l = mw.workspace.add_dataset_bytes(left_1n, source_name="l1n.csv")[0]
        d_r = mw.workspace.add_dataset_bytes(right_1n, source_name="r1n.csv")[0]
        st_lk, lk_body = _dispatch_json_post(
            mw,
            "/api/views/link",
            {"left_id": d_l.dataset_id, "right_id": d_r.dataset_id, "title": "link_1n"},
        )
        assert st_lk == 201
        lk_id = lk_body["descriptor"]["target_id"]
        r_ps = mw.dispatch("GET", f"/api/targets/{lk_id}/model?mode=scatter&x=age&y=height", {})
        assert r_ps.status == 200
        d_ps = json.loads(r_ps.body.decode("utf-8"))
        assert d_ps["pseudoreplication_warning"] is True
        r_cross = mw.dispatch("GET", f"/api/targets/{lk_id}/model?mode=scatter&x=age&y=score", {})
        assert r_cross.status == 200
        assert json.loads(r_cross.body.decode("utf-8"))["pseudoreplication_warning"] is False
    finally:
        mw.close()


_NODE_FRONTEND_HARNESS = r"""
const fs = require("node:fs");
const vm = require("node:vm");

const config = JSON.parse(fs.readFileSync(0, "utf8"));
const html = fs.readFileSync(config.indexHtmlPath, "utf8");
const jsCode = fs.readFileSync(config.appJsPath, "utf8");

class MockNode {
  constructor(tagName, ns = null) {
    this.tagName = String(tagName || "").toLowerCase();
    this.namespaceURI = ns;
    this.attrs = {};
    this.childNodes = [];
    this.parentNode = null;
    this.dataset = {};
    this.listeners = new Map();
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.open = false;
    this.tabIndex = 0;
    this.className = "";
    this.classList = {
      add() {},
      remove() {},
    };
    this._value = "";
    this._text = "";
    this.selected = false;
    this.files = [];
  }
  get firstChild() {
    return this.childNodes[0] || null;
  }
  get textContent() {
    if (this.childNodes.length === 0) return this._text;
    return this.childNodes.map((c) => c.textContent).join("");
  }
  set textContent(v) {
    this.childNodes = [];
    this._text = v === null || v === undefined ? "" : String(v);
  }
  get value() {
    if (this.tagName === "select") {
      const opts = this.childNodes.filter((c) => c.tagName === "option");
      const sel = opts.find((o) => o.selected) || opts[0];
      return sel ? sel.value : this._value;
    }
    return this._value;
  }
  set value(v) {
    this._value = String(v);
    if (this.tagName === "select") {
      for (const c of this.childNodes) {
        if (c.tagName === "option") {
          c.selected = c.value === this._value;
        }
      }
    }
  }
  appendChild(child) {
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    const idx = this.childNodes.indexOf(child);
    if (idx >= 0) this.childNodes.splice(idx, 1);
    child.parentNode = null;
    return child;
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === "id") this.id = String(v);
    if (k === "class") this.className = String(v);
    if (k === "value") this.value = String(v);
    if (k.startsWith("data-")) {
      const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      this.dataset[camel] = String(v);
    }
  }
  getAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
  }
  removeAttribute(k) {
    delete this.attrs[k];
  }
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  dispatchEvent(evt) {
    const list = this.listeners.get(evt.type) || [];
    for (const fn of list) fn(evt);
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const ch of node.childNodes) {
        const isCb = ch.tagName === "input" && ch.attrs.type === "checkbox";
        if (sel === 'input[type="checkbox"]:checked' && isCb && ch.checked) {
          out.push(ch);
        } else if (sel === 'input[type="checkbox"]' && isCb) {
          out.push(ch);
        }
        walk(ch);
      }
    };
    walk(this);
    return out;
  }
  contains(other) {
    return other === this;
  }
  focus() {}
  scrollIntoView() {}
  showModal() {
    this.open = true;
  }
  close() {
    this.open = false;
  }
}

const byId = new Map();
const tagRe = /<([a-zA-Z0-9]+)([^>]*)\bid="([^"]+)"([^>]*)>/g;
let match;
while ((match = tagRe.exec(html)) !== null) {
  const [, tag, pre, id, post] = match;
  const node = new MockNode(tag);
  node.id = id;
  node.attrs.id = id;
  const fullAttrs = pre + " " + post;
  if (/\bchecked\b/.test(fullAttrs)) node.checked = true;
  if (/\bhidden\b/.test(fullAttrs)) node.hidden = true;
  const roleM = /role="([^"]+)"/.exec(fullAttrs);
  if (roleM) node.attrs.role = roleM[1];
  const selM = /aria-selected="([^"]+)"/.exec(fullAttrs);
  if (selM) node.attrs["aria-selected"] = selM[1];
  const panelM = /data-panel="([^"]+)"/.exec(fullAttrs);
  if (panelM) node.dataset.panel = panelM[1];
  byId.set(id, node);
}

const uploadSilo = new MockNode("section");
const tabs = Array.from(byId.values()).filter((n) => n.attrs.role === "tab");
const panels = Array.from(byId.values()).filter((n) => n.attrs.role === "tabpanel");

const documentObj = {
  documentElement: { dataset: {} },
  getElementById(id) {
    return byId.get(id) || null;
  },
  querySelector(sel) {
    if (sel === ".upload-silo") return uploadSilo;
    return null;
  },
  querySelectorAll(sel) {
    if (sel === '[role="tab"]') return tabs;
    if (sel === '[role="tabpanel"]') return panels;
    return [];
  },
  createElement(tag) {
    return new MockNode(tag);
  },
  createElementNS(ns, tag) {
    return new MockNode(tag, ns);
  },
  createTextNode(txt) {
    const n = new MockNode("#text");
    n._text = String(txt);
    return n;
  },
};

const pendingTimers = new Set();
const windowObj = {
  addEventListener() {},
  setTimeout(fn, ms) {
    const t = setTimeout(fn, Math.min(ms || 0, 5));
    pendingTimers.add(t);
    return t;
  },
  clearTimeout(t) {
    clearTimeout(t);
    pendingTimers.delete(t);
  },
  setInterval() {
    return 1;
  },
  clearInterval() {},
};

const routes = config.routes;
const dashboardStore = {
  modules: JSON.parse(JSON.stringify(config.initialDashboardModules || [])),
  maxModules: 4,
  nextSeq: 1,
  requests: [],
};

async function mockFetch(url, options = {}) {
  const key = String(url);
  const method = String((options && options.method) || "GET").toUpperCase();

  if (config.enableDashboardApi && key.startsWith("/api/dashboard/")) {
    const bodyObj =
      options && typeof options.body === "string" && options.body
        ? JSON.parse(options.body)
        : {};
    dashboardStore.requests.push({ method, url: key, body: bodyObj });

    if (method === "GET" && key === "/api/dashboard/modules") {
      return {
        ok: true,
        status: 200,
        statusText: "OK",
        async json() {
          return {
            modules: JSON.parse(JSON.stringify(dashboardStore.modules)),
            max_modules: dashboardStore.maxModules,
          };
        },
      };
    }
    if (method === "POST" && key === "/api/dashboard/modules") {
      if (dashboardStore.modules.length >= dashboardStore.maxModules) {
        return {
          ok: false,
          status: 409,
          statusText: "Conflict",
          async json() {
            return {
              error: {
                type: "DashboardLimitError",
                message: `Main dashboard is limited to ${dashboardStore.maxModules} modules.`,
              },
            };
          },
        };
      }
      const id = `mod_${dashboardStore.nextSeq++}`;
      const title =
        bodyObj.title ||
        (bodyObj.kind === "attribute_distribution"
          ? `${bodyObj.attribute_col} (${bodyObj.dist_mode === "ecdf" ? "ECDF / KM" : "Histogram"})`
          : bodyObj.assoc_mode === "pca"
            ? `PCA Biplot (${bodyObj.target_id})`
            : `${bodyObj.x_col} -> ${bodyObj.y_col}`);
      const rec = {
        module_id: id,
        position: dashboardStore.modules.length,
        created_at: "2026-12-29T00:00:00+00:00",
        kind: bodyObj.kind,
        target_id: bodyObj.target_id,
        title,
        notes: bodyObj.notes || "",
        assoc_mode: bodyObj.assoc_mode || "grouped",
        x_col: bodyObj.x_col || "",
        y_col: bodyObj.y_col || "",
        group_col: bodyObj.group_col || "",
        trend_model: bodyObj.trend_model || "ols_linear",
        error_mode: bodyObj.error_mode || "ci95",
        show_overlay: bodyObj.show_overlay !== false,
        log_x: Boolean(bodyObj.log_x),
        log_y: Boolean(bodyObj.log_y),
        show_residuals: Boolean(bodyObj.show_residuals),
        show_density_grid: Boolean(bodyObj.show_density_grid),
        show_derivative: Boolean(bodyObj.show_derivative),
        show_cat_heatmap: Boolean(bodyObj.show_cat_heatmap),
        attribute_col: bodyObj.attribute_col || "",
        dist_mode: bodyObj.dist_mode || "hist",
      };
      dashboardStore.modules.push(rec);
      return {
        ok: true,
        status: 201,
        statusText: "Created",
        async json() {
          return {
            module: JSON.parse(JSON.stringify(rec)),
            modules: JSON.parse(JSON.stringify(dashboardStore.modules)),
            max_modules: dashboardStore.maxModules,
          };
        },
      };
    }
    if (method === "POST" && key === "/api/dashboard/clear") {
      dashboardStore.modules = [];
      return {
        ok: true,
        status: 200,
        statusText: "OK",
        async json() {
          return { modules: [], max_modules: dashboardStore.maxModules };
        },
      };
    }
    const modPrefix = "/api/dashboard/modules/";
    if (key.startsWith(modPrefix)) {
      const modId = decodeURIComponent(key.slice(modPrefix.length));
      const idx = dashboardStore.modules.findIndex((m) => m.module_id === modId);
      if (idx < 0) {
        return {
          ok: false,
          status: 404,
          statusText: "Not Found",
          async json() {
            return { error: { type: "CatalogNotFoundError", message: "Not found" } };
          },
        };
      }
      if (method === "PATCH") {
        const cur = dashboardStore.modules[idx];
        if (typeof bodyObj.notes === "string") cur.notes = bodyObj.notes;
        if (typeof bodyObj.title === "string") cur.title = bodyObj.title;
        if (typeof bodyObj.position === "number") {
          const maxPos = dashboardStore.modules.length - 1;
          const clamped = Math.max(0, Math.min(maxPos, bodyObj.position));
          dashboardStore.modules.splice(idx, 1);
          dashboardStore.modules.splice(clamped, 0, cur);
          dashboardStore.modules.forEach((m, i) => {
            m.position = i;
          });
        }
        return {
          ok: true,
          status: 200,
          statusText: "OK",
          async json() {
            return {
              module: JSON.parse(JSON.stringify(cur)),
              modules: JSON.parse(JSON.stringify(dashboardStore.modules)),
              max_modules: dashboardStore.maxModules,
            };
          },
        };
      }
      if (method === "DELETE") {
        dashboardStore.modules.splice(idx, 1);
        dashboardStore.modules.forEach((m, i) => {
          m.position = i;
        });
        return {
          ok: true,
          status: 200,
          statusText: "OK",
          async json() {
            return {
              removed: modId,
              modules: JSON.parse(JSON.stringify(dashboardStore.modules)),
              max_modules: dashboardStore.maxModules,
            };
          },
        };
      }
    }
  }

  let payload = routes[key];
  if (payload === undefined) {
    for (const [k, v] of Object.entries(routes)) {
      if (key.startsWith(k)) {
        payload = v;
        break;
      }
    }
  }
  if (payload === undefined) {
    return {
      ok: false,
      status: 404,
      statusText: "Not Found",
      async json() {
        return { error: { type: "NotFound", message: `Unmocked URL: ${key}` } };
      },
    };
  }
  return {
    ok: true,
    status: 200,
    statusText: "OK",
    async json() {
      return JSON.parse(JSON.stringify(payload));
    },
  };
}

const sandbox = {
  window: windowObj,
  document: documentObj,
  navigator: { sendBeacon() {} },
  fetch: mockFetch,
  AbortController,
  URLSearchParams,
  FormData: class {},
  XMLHttpRequest: class {},
  console,
  Math,
  Number,
  String,
  Array,
  Object,
  Map,
  Set,
  Date,
  JSON,
  Error,
  Promise,
  encodeURIComponent,
  decodeURIComponent,
  setTimeout: windowObj.setTimeout,
  clearTimeout: windowObj.clearTimeout,
  setInterval: windowObj.setInterval,
  clearInterval: windowObj.clearInterval,
};

vm.createContext(sandbox);
vm.runInContext(jsCode, sandbox, { filename: "app.js" });

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 25));
}

function serializeTree(node) {
  if (!node) return null;
  return {
    tag: node.tagName,
    attrs: node.attrs,
    text: node.childNodes.length === 0 ? node._text : undefined,
    children: node.childNodes.map(serializeTree),
  };
}

(async () => {
  await flush();
  await flush();

  const trendSelect = byId.get("assoc-trend-model");
  const modeGrouped = byId.get("mode-grouped");
  const modeScatter = byId.get("mode-scatter");
  const modePca = byId.get("mode-pca");
  const overlayToggle = byId.get("assoc-overlay-toggle");
  const svgHost = byId.get("assoc-svg-host");
  const targetRail = byId.get("target-rail");
  const distColSelect = byId.get("dist-col-select");
  const btnDistHist = byId.get("btn-dist-hist");
  const btnDistEcdf = byId.get("btn-dist-ecdf");
  const btnAddAssoc = byId.get("btn-add-assoc-module");
  const btnAddDist = byId.get("btn-add-dist-module");
  const dashboardGrid = byId.get("dashboard-grid");
  const dashboardEmpty = byId.get("dashboard-empty");
  const dashboardSlotBadge = byId.get("dashboard-slot-badge");
  const statModules = byId.get("stat-modules");
  const btnDashClear = byId.get("btn-dashboard-clear");

  function findFirst(node, predicate) {
    if (!node) return null;
    if (predicate(node)) return node;
    for (const ch of node.childNodes || []) {
      const hit = findFirst(ch, predicate);
      if (hit) return hit;
    }
    return null;
  }

  function findAll(node, predicate, acc = []) {
    if (!node) return acc;
    if (predicate(node)) acc.push(node);
    for (const ch of node.childNodes || []) {
      findAll(ch, predicate, acc);
    }
    return acc;
  }

  const getDashboardSnapshot = () => {
    const cards = (dashboardGrid.childNodes || []).map((card) => {
      const h2 = findFirst(card, (n) => n.tagName === "h2");
      const inf = findFirst(card, (n) => n.className === "inference-strip");
      const kpis = findAll(card, (n) => n.className === "kpi-box").map((box) => ({
        label: box.childNodes[0] ? box.childNodes[0].textContent : "",
        value: box.childNodes[1] ? box.childNodes[1].textContent : "",
      }));
      const svg = findFirst(card, (n) => n.tagName === "svg");
      const titleNode = svg ? findFirst(svg, (n) => n.tagName === "title") : null;
      const figcap = findFirst(card, (n) => n.tagName === "figcaption");
      const details = findFirst(card, (n) => n.tagName === "details");
      const summary = details ? findFirst(details, (n) => n.tagName === "summary") : null;
      const tables = findAll(card, (n) => n.tagName === "table");
      const textarea = findFirst(card, (n) => n.tagName === "textarea");
      const posthocWrap = findFirst(card, (n) => n.className === "posthoc-wrap");
      return {
        moduleId: card.dataset.moduleId,
        kind: card.dataset.moduleKind,
        heading: h2 ? h2.textContent : "",
        inferenceHidden: inf ? Boolean(inf.hidden) : null,
        inferenceText: inf ? inf.textContent : "",
        kpis,
        hasSvg: Boolean(svg),
        svgTitleId: titleNode ? titleNode.attrs.id : null,
        svgTitleText: titleNode ? titleNode.textContent : null,
        figcaption: figcap ? figcap.textContent : "",
        detailsSummary: summary ? summary.textContent : "",
        summaryTableRowCount: tables[0] ? findAll(tables[0], (n) => n.tagName === "tr").length : 0,
        posthocVisible: posthocWrap ? !posthocWrap.hidden : false,
        notesValue: textarea ? textarea.value : "",
      };
    });
    const activeTab = tabs.find((t) => t.getAttribute("aria-selected") === "true");
    return {
      activeTabId: activeTab ? activeTab.id : null,
      emptyHidden: Boolean(dashboardEmpty.hidden),
      gridHidden: Boolean(dashboardGrid.hidden),
      slotBadge: dashboardSlotBadge ? dashboardSlotBadge.textContent : "",
      statModules: statModules ? statModules.textContent : "",
      addAssocText: btnAddAssoc ? btnAddAssoc.textContent : "",
      addAssocDisabled: btnAddAssoc ? Boolean(btnAddAssoc.disabled) : null,
      addDistText: btnAddDist ? btnAddDist.textContent : "",
      addDistDisabled: btnAddDist ? Boolean(btnAddDist.disabled) : null,
      cards,
    };
  };

  const getTrendState = () => ({
    value: trendSelect.value,
    options: trendSelect.childNodes.map((o) => ({
      value: o.value,
      label: o.textContent,
      selected: Boolean(o.selected),
    })),
  });

  const results = { steps: [], dashboardRequests: dashboardStore.requests };

  for (const step of config.steps || []) {
    if (step.action === "snapshot_trend") {
      results.steps.push({ name: step.name, trend: getTrendState() });
    } else if (step.action === "select_scatter") {
      modeScatter.checked = true;
      modeScatter.dispatchEvent({ type: "change" });
      await flush();
      await flush();
      results.steps.push({ name: step.name, trend: getTrendState() });
    } else if (step.action === "select_assoc_mode") {
      const modeMap = { grouped: modeGrouped, scatter: modeScatter, pca: modePca };
      for (const [k, node] of Object.entries(modeMap)) {
        if (node) node.checked = k === step.mode;
      }
      if (modeMap[step.mode]) {
        modeMap[step.mode].dispatchEvent({ type: "change" });
      }
      await flush();
      await flush();
      results.steps.push({ name: step.name, dashboard: getDashboardSnapshot() });
    } else if (step.action === "select_trend") {
      trendSelect.value = step.value;
      trendSelect.dispatchEvent({ type: "change" });
      await flush();
      results.steps.push({
        name: step.name,
        trend: getTrendState(),
        svg: serializeTree(svgHost.childNodes[0] || null),
      });
    } else if (step.action === "set_overlay") {
      overlayToggle.checked = Boolean(step.checked);
      overlayToggle.dispatchEvent({ type: "change" });
      await flush();
      results.steps.push({
        name: step.name,
        svg: serializeTree(svgHost.childNodes[0] || null),
      });
    } else if (step.action === "click_target") {
      const btn = targetRail.childNodes[step.index];
      btn.dispatchEvent({ type: "click" });
      await flush();
      await flush();
      results.steps.push({ name: step.name, trend: getTrendState() });
    } else if (step.action === "set_route_and_reload_target") {
      routes[step.url] = step.payload;
      const btn = targetRail.childNodes[step.index || 0];
      btn.dispatchEvent({ type: "click" });
      await flush();
      await flush();
    } else if (step.action === "select_dist_col") {
      distColSelect.value = step.value;
      distColSelect.dispatchEvent({ type: "change" });
      await flush();
      await flush();
    } else if (step.action === "select_dist_mode") {
      const targetBtn = step.mode === "ecdf" ? btnDistEcdf : btnDistHist;
      if (targetBtn) targetBtn.dispatchEvent({ type: "click" });
      await flush();
      await flush();
    } else if (step.action === "add_assoc_module") {
      btnAddAssoc.dispatchEvent({ type: "click" });
      await flush();
      await flush();
      results.steps.push({ name: step.name, dashboard: getDashboardSnapshot() });
    } else if (step.action === "add_dist_module") {
      btnAddDist.dispatchEvent({ type: "click" });
      await flush();
      await flush();
      results.steps.push({ name: step.name, dashboard: getDashboardSnapshot() });
    } else if (step.action === "edit_module_notes") {
      const card = dashboardGrid.childNodes[step.index];
      const ta = findFirst(card, (n) => n.tagName === "textarea");
      ta.value = step.notes;
      ta.dispatchEvent({ type: "change" });
      await flush();
      results.steps.push({ name: step.name, dashboard: getDashboardSnapshot() });
    } else if (step.action === "click_module_action") {
      const card = dashboardGrid.childNodes[step.index];
      const btn = findFirst(
        card,
        (n) => n.tagName === "button" && n.textContent === step.label
      );
      btn.dispatchEvent({ type: "click" });
      await flush();
      await flush();
      results.steps.push({
        name: step.name,
        dashboard: getDashboardSnapshot(),
        trend: getTrendState(),
      });
    } else if (step.action === "click_clear_dashboard") {
      btnDashClear.dispatchEvent({ type: "click" });
      await flush();
      results.steps.push({ name: step.name, dashboard: getDashboardSnapshot() });
    } else if (step.action === "snapshot_dashboard") {
      results.steps.push({ name: step.name, dashboard: getDashboardSnapshot() });
    }
  }

  for (const t of pendingTimers) clearTimeout(t);
  process.stdout.write(JSON.stringify(results));
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""


def _run_node_frontend(
    routes: dict[str, Any],
    steps: list[dict[str, Any]],
    *,
    enable_dashboard_api: bool = False,
) -> dict[str, Any]:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not installed; skipping headless DOM/SVG harness")
    payload = json.dumps(
        {
            "indexHtmlPath": str(STATIC_DIR / "index.html"),
            "appJsPath": str(STATIC_DIR / "app.js"),
            "routes": routes,
            "steps": steps,
            "enableDashboardApi": enable_dashboard_api,
        }
    )
    proc = subprocess.run(
        [node_bin, "-e", _NODE_FRONTEND_HARNESS],
        input=payload,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_scatter_trend_selector_defaults_to_baseline_ols_without_auto_option() -> None:
    """Trend model dropdown must autoselect baseline OLS Linear with no duplicate Auto option."""
    js_text = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert "Auto (Best AIC)" not in js_text
    assert 'trendModel: "ols_linear"' in js_text

    mw = LabBoardMiddleware(":memory:")
    try:
        # Target 1: linear dataset (recommended_model == ols_linear).
        lin_csv = (
            "x_val,y_val\n"
            + "".join(f"{i},{2.0 * i + 1.0 + (i % 3) * 0.2:.3f}\n" for i in range(1, 31))
        ).encode()
        ds_lin = mw.workspace.add_dataset_bytes(lin_csv, source_name="linear_pair.csv")[0]

        # Target 2: strong 4PL sigmoid (recommended_model == four_param_logistic).
        sig_lines = ["dose,resp"]
        for i in range(32):
            dose = round(0.5 * (1.35**i), 4)
            resp = round(10.0 + 90.0 / (1.0 + (dose / 50.0) ** 1.6), 4)
            sig_lines.append(f"{dose},{resp}")
        ds_sig = mw.workspace.add_dataset_bytes(
            ("\n".join(sig_lines) + "\n").encode(), source_name="sigmoid_pair.csv"
        )[0]

        ws_payload = json.loads(mw.dispatch("GET", "/api/workspace", {}).body.decode("utf-8"))
        vis_lin = json.loads(
            mw.dispatch(
                "GET", f"/api/targets/{ds_lin.dataset_id}/visibility?limit=1500", {}
            ).body.decode("utf-8")
        )
        vis_sig = json.loads(
            mw.dispatch(
                "GET", f"/api/targets/{ds_sig.dataset_id}/visibility?limit=1500", {}
            ).body.decode("utf-8")
        )
        mod_lin = json.loads(
            mw.dispatch(
                "GET", f"/api/targets/{ds_lin.dataset_id}/model?mode=scatter&x=x_val&y=y_val", {}
            ).body.decode("utf-8")
        )
        mod_sig = json.loads(
            mw.dispatch(
                "GET", f"/api/targets/{ds_sig.dataset_id}/model?mode=scatter&x=dose&y=resp", {}
            ).body.decode("utf-8")
        )
        assert mod_lin["recommended_model"] == "ols_linear"
        assert mod_sig["recommended_model"] == "four_param_logistic"

        routes = {
            "/api/workspace": ws_payload,
            f"/api/targets/{ds_lin.dataset_id}/visibility": vis_lin,
            f"/api/targets/{ds_sig.dataset_id}/visibility": vis_sig,
            f"/api/targets/{ds_lin.dataset_id}/model": mod_lin,
            f"/api/targets/{ds_sig.dataset_id}/model": mod_sig,
        }
        res = _run_node_frontend(
            routes,
            [
                {"action": "snapshot_trend", "name": "initial_linear"},
                {"action": "select_trend", "name": "manual_quad", "value": "polynomial_quadratic"},
                {"action": "click_target", "name": "switch_to_sigmoid", "index": 1},
            ],
        )

        # 1. On linear target: autoselected on ols_linear, single OLS Linear entry, zero Auto tags.
        t_lin = res["steps"][0]["trend"]
        assert t_lin["value"] == "ols_linear"
        assert t_lin["options"][0]["value"] == "ols_linear"
        assert t_lin["options"][0]["selected"] is True
        assert t_lin["options"][0]["label"].startswith("OLS Linear")
        assert all(opt["value"] != "auto" for opt in t_lin["options"])
        assert all("Auto" not in opt["label"] for opt in t_lin["options"])
        assert sum(1 for opt in t_lin["options"] if opt["value"] == "ols_linear") == 1

        # 2. Switching to sigmoid target (where backend recommends 4PL) still resets & defaults
        #    cleanly to baseline OLS Linear without an Auto option.
        t_sig = res["steps"][2]["trend"]
        assert t_sig["value"] == "ols_linear"
        assert t_sig["options"][0]["value"] == "ols_linear"
        assert t_sig["options"][0]["selected"] is True
        assert all(opt["value"] != "auto" for opt in t_sig["options"])
        assert all("Auto" not in opt["label"] for opt in t_sig["options"])
    finally:
        mw.close()


def _extract_ec50_svg_geometry(svg: dict[str, Any]) -> dict[str, Any]:
    """Extract plotLayer index, EC50 pill rect/text, and red crosshairs/diamond from SVG tree."""
    children = svg.get("children") or []
    plot_layer_idx = -1
    plot_layer = None
    pill_text_idx = -1
    pill_rect = None
    pill_text = None

    for idx, ch in enumerate(children):
        if ch.get("tag") == "g" and str(ch.get("attrs", {}).get("clip-path", "")).startswith(
            "url(#scatter-clip-"
        ):
            plot_layer_idx = idx
            plot_layer = ch
        if ch.get("tag") == "text" and str(ch.get("text", "")).startswith("[EC50 = "):
            pill_text_idx = idx
            pill_text = ch
            if idx > 0 and children[idx - 1].get("tag") == "rect":
                pill_rect = children[idx - 1]

    red_lines = []
    red_diamonds = []
    if plot_layer:
        for ch in plot_layer.get("children") or []:
            attrs = ch.get("attrs") or {}
            if ch.get("tag") == "line" and attrs.get("stroke") == "var(--accent-red)":
                red_lines.append(
                    {
                        "x1": float(attrs["x1"]),
                        "y1": float(attrs["y1"]),
                        "x2": float(attrs["x2"]),
                        "y2": float(attrs["y2"]),
                    }
                )
            elif ch.get("tag") == "polygon" and attrs.get("stroke") == "var(--accent-red)":
                pts = [
                    tuple(float(c) for c in pair.split(","))
                    for pair in str(attrs.get("points", "")).split()
                    if "," in pair
                ]
                cx = sum(p[0] for p in pts) / len(pts)
                cy = sum(p[1] for p in pts) / len(pts)
                red_diamonds.append({"cx": cx, "cy": cy})

    rect_box = None
    if pill_rect:
        ra = pill_rect.get("attrs") or {}
        rect_box = {
            "x": float(ra["x"]),
            "y": float(ra["y"]),
            "width": float(ra["width"]),
            "height": float(ra["height"]),
            "dash": ra.get("stroke-dasharray"),
        }

    return {
        "viewBox": (svg.get("attrs") or {}).get("viewBox"),
        "plot_layer_idx": plot_layer_idx,
        "pill_text_idx": pill_text_idx,
        "pill_text": pill_text.get("text") if pill_text else None,
        "pill_rect": rect_box,
        "red_lines": red_lines,
        "red_diamonds": red_diamonds,
    }


def test_scatter_4pl_ec50_annotation_stays_inside_plot_bounds() -> None:
    """4PL [EC50] SVG badge must stay inside plot bounds for off-scale, edge, and log_x fits."""
    mw = LabBoardMiddleware(":memory:")
    try:
        # Base synthetic dataset (shape matches scatter mode x/y measures).
        csv_lines = ["residual_sugar,density"] + [
            f"{0.6 + i * 2.0:.3f},{0.988 + i * 0.0015:.5f}" for i in range(34)
        ]
        ds = mw.workspace.add_dataset_bytes(
            ("\n".join(csv_lines) + "\n").encode(), source_name="wine_like.csv"
        )[0]
        ws_payload = json.loads(mw.dispatch("GET", "/api/workspace", {}).body.decode("utf-8"))
        vis_payload = json.loads(
            mw.dispatch(
                "GET", f"/api/targets/{ds.dataset_id}/visibility?limit=1500", {}
            ).body.decode("utf-8")
        )
        base_model = json.loads(
            mw.dispatch(
                "GET",
                f"/api/targets/{ds.dataset_id}/model?mode=scatter&x=residual_sugar&y=density",
                {},
            ).body.decode("utf-8")
        )

        # Plot area constants in renderScatterModelSvg: W=760, H=398, m={t:30, r:32, b:58, l:78}
        plot_left, plot_right = 78.0, 728.0
        plot_top, plot_bottom = 30.0, 340.0

        def _build_4pl_model(
            *,
            x_min: float,
            x_max: float,
            y_min: float,
            y_max: float,
            ec50: float,
            bottom: float,
            top: float,
            log_x: bool = False,
        ) -> dict[str, Any]:
            model = json.loads(json.dumps(base_model))
            model["log_x"] = log_x
            model["x_min"] = x_min
            model["x_max"] = x_max
            model["y_min"] = y_min
            model["y_max"] = y_max
            model["points"] = [
                [x_min, y_min, -1, 1, x_min, y_min],
                [0.5 * (x_min + x_max), 0.5 * (y_min + y_max), -1, 2, x_min, y_min],
                [x_max, y_max, -1, 3, x_max, y_max],
            ]
            model["models"]["four_param_logistic"] = {
                "name": "four_param_logistic",
                "label": "4PL Dose-Response Sigmoid",
                "available": True,
                "converged": True,
                "bottom": bottom,
                "top": top,
                "ec50": ec50,
                "r_squared": 0.7067,
                "adj_r_squared": 0.7066,
                "rmse": 0.0016,
                "aic": -62935.3,
                "equation": f"4PL EC50={ec50}",
                "curve": {
                    "x": [x_min, 0.5 * (x_min + x_max), x_max],
                    "y_hat": [y_min, 0.5 * (y_min + y_max), y_max],
                },
            }
            return model

        model_url = f"/api/targets/{ds.dataset_id}/model"
        off_scale_model = _build_4pl_model(
            x_min=0.6,
            x_max=65.8,
            y_min=0.98711,
            y_max=1.03898,
            ec50=160.236552,
            bottom=0.991374,
            top=1.14272,
        )
        in_domain_cases = [
            # Interior
            ("interior", 0.0, 100.0, 0.0, 100.0, 50.0, 10.0, 90.0, False),
            # Near right edge (would overflow right plot border before fix)
            ("right_edge", 0.0, 100.0, 0.0, 100.0, 96.0, 20.0, 80.0, False),
            # Near left + top edge (must flip below diamond and stay inside left/top borders)
            ("left_top_edge", 0.0, 100.0, 0.0, 100.0, 3.0, 95.0, 101.0, False),
            # Near bottom edge (must clamp above X-axis)
            ("bottom_edge", 0.0, 100.0, 0.0, 100.0, 45.0, -4.0, 2.0, False),
            # log_x=True: ec50 is already in log10(x) space (~2.01 in [0.301, 3.699])
            ("log_x", 0.30103, 3.69897, 10.0, 100.0, 2.00984, 7.662942, 98.496755, True),
        ]

        steps: list[dict[str, Any]] = [
            {"action": "select_trend", "name": "off_scale_on", "value": "four_param_logistic"},
            {"action": "set_overlay", "name": "off_scale_hidden", "checked": False},
            {"action": "set_overlay", "name": "restore_overlay", "checked": True},
        ]
        for label, x_min, x_max, y_min, y_max, ec50, bot, top, is_log_x in in_domain_cases:
            steps.append(
                {
                    "action": "set_route_and_reload_target",
                    "url": model_url,
                    "payload": _build_4pl_model(
                        x_min=x_min,
                        x_max=x_max,
                        y_min=y_min,
                        y_max=y_max,
                        ec50=ec50,
                        bottom=bot,
                        top=top,
                        log_x=is_log_x,
                    ),
                }
            )
            steps.append({"action": "select_trend", "name": label, "value": "four_param_logistic"})

        routes = {
            "/api/workspace": ws_payload,
            f"/api/targets/{ds.dataset_id}/visibility": vis_payload,
            model_url: off_scale_model,
        }
        res = _run_node_frontend(routes, steps)
        by_name = {s["name"]: s for s in res["steps"]}

        # 1. Exact winequality-white residual_sugar vs density extrapolated EC50=160.237 case.
        off_on = _extract_ec50_svg_geometry(by_name["off_scale_on"]["svg"])
        off_hidden = _extract_ec50_svg_geometry(by_name["off_scale_hidden"]["svg"])
        assert off_on["viewBox"] == "0 0 760 398"
        assert off_on["pill_text"] == "[EC50 = 160.237]"
        assert off_on["pill_text_idx"] > off_on["plot_layer_idx"] >= 0
        rect = off_on["pill_rect"]
        assert rect is not None
        assert rect["x"] >= plot_left
        assert rect["x"] + rect["width"] <= plot_right
        assert rect["y"] >= plot_top
        assert rect["y"] + rect["height"] <= plot_bottom
        assert rect["dash"] == "3 2"
        assert off_on["red_lines"] == []
        assert off_on["red_diamonds"] == []
        # Unchecking "Show Trend Model & 95% CI" hides the EC50 SVG pill.
        assert off_hidden["pill_text"] is None
        assert off_hidden["pill_rect"] is None

        # 2. In-domain interior, right-edge, left-edge, top-edge, bottom-edge, and log_x cases.
        for label, *_ in in_domain_cases:
            geom = _extract_ec50_svg_geometry(by_name[label]["svg"])
            assert geom["pill_text"] is not None, label
            assert geom["pill_text_idx"] > geom["plot_layer_idx"] >= 0, label
            rbox = geom["pill_rect"]
            assert rbox is not None, label
            assert rbox["dash"] is None, label
            assert rbox["x"] >= plot_left, (label, rbox)
            assert rbox["x"] + rbox["width"] <= plot_right, (label, rbox)
            assert rbox["y"] >= plot_top, (label, rbox)
            assert rbox["y"] + rbox["height"] <= plot_bottom, (label, rbox)
            assert len(geom["red_lines"]) == 2, label
            assert len(geom["red_diamonds"]) == 1, label
            dm = geom["red_diamonds"][0]
            assert plot_left <= dm["cx"] <= plot_right, (label, dm)
            assert plot_top <= dm["cy"] <= plot_bottom, (label, dm)
            # Pill rect must never cover the diamond target center.
            covers_x = rbox["x"] <= dm["cx"] <= rbox["x"] + rbox["width"]
            covers_y = rbox["y"] <= dm["cy"] <= rbox["y"] + rbox["height"]
            assert not (covers_x and covers_y), (label, rbox, dm)
    finally:
        mw.close()


def test_dashboard_modules_crud_four_module_limit_and_sqlite_persistence(tmp_path: Path) -> None:
    """Dashboard modules persist in SQLite, support [A]/[B] kinds, and enforce the 4-module cap."""
    db_file = tmp_path / "dashboard_study.sqlite"
    mw = LabBoardMiddleware(db_file)
    try:
        st_demo, _ = _dispatch_json_post(mw, "/api/datasets/demo", {})
        assert st_demo == 201

        # Empty initially on both /api/dashboard/modules and /api/workspace.
        r_init = mw.dispatch("GET", "/api/dashboard/modules", {})
        assert r_init.status == 200
        init_body = json.loads(r_init.body.decode("utf-8"))
        assert init_body["modules"] == []
        assert init_body["max_modules"] == 4

        ws_init = json.loads(mw.dispatch("GET", "/api/workspace", {}).body.decode("utf-8"))
        assert ws_init["dashboard_modules"] == []
        assert ws_init["max_dashboard_modules"] == 4

        # Validation errors: unknown target -> 404, missing column -> 404, blank column -> 400.
        st_bad_t, _ = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "attribute_distribution",
                "target_id": "no_such_target",
                "attribute_col": "age_years",
            },
        )
        assert st_bad_t == 404

        st_bad_col, _ = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "pairwise_association",
                "target_id": "site_alpha_mri",
                "assoc_mode": "scatter",
                "x_col": "age_years",
                "y_col": "missing_col",
            },
        )
        assert st_bad_col == 404

        st_blank, _ = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "attribute_distribution",
                "target_id": "site_alpha_mri",
                "attribute_col": "",
            },
        )
        assert st_blank == 400

        # Add 4 modules spanning [A] scatter, [A] grouped, [A] PCA, and [B] distribution.
        st1, b1 = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "pairwise_association",
                "target_id": "site_alpha_mri",
                "assoc_mode": "scatter",
                "x_col": "age_years",
                "y_col": "hippocampus_vol_mm3",
                "trend_model": "ols_linear",
                "show_overlay": True,
                "notes": "Strong negative slope across age.",
            },
        )
        assert st1 == 201
        m1 = b1["module"]
        assert m1["position"] == 0
        assert "age (years)" in m1["title"]
        assert "hippocampus_vol" in m1["title"]
        assert m1["notes"] == "Strong negative slope across age."

        st2, b2 = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "pairwise_association",
                "target_id": "clinical_assay",
                "assoc_mode": "grouped",
                "x_col": "cohort",
                "y_col": "biomarker_crp_mg_l",
                "error_mode": "violin_box",
            },
        )
        assert st2 == 201
        m2 = b2["module"]
        assert m2["position"] == 1
        assert "cohort →" in m2["title"]

        st3, b3 = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "attribute_distribution",
                "target_id": "clinical_assay",
                "attribute_col": "analyte_lod_ug_ml",
                "dist_mode": "hist",
            },
        )
        assert st3 == 201
        m3 = b3["module"]
        assert m3["position"] == 2
        assert "Histogram" in m3["title"]

        st4, b4 = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "pairwise_association",
                "target_id": "site_alpha_mri",
                "assoc_mode": "pca",
                "group_col": "site",
            },
        )
        assert st4 == 201
        m4 = b4["module"]
        assert m4["position"] == 3
        assert m4["title"].startswith("PCA Biplot")
        assert len(b4["modules"]) == 4

        # 5th module MUST be rejected with HTTP 409 DashboardLimitError.
        st5, b5 = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "attribute_distribution",
                "target_id": "site_alpha_mri",
                "attribute_col": "age_years",
                "dist_mode": "ecdf",
            },
        )
        assert st5 == 409
        assert b5["error"]["type"] == "DashboardLimitError"

        # PATCH notes and reorder position (move m4 from index 3 to index 0).
        r_patch = mw.dispatch(
            "PATCH",
            f"/api/dashboard/modules/{m4['module_id']}",
            {"Content-Type": "application/json"},
            json.dumps({"notes": "Site separation along PC1", "position": 0}).encode(),
        )
        assert r_patch.status == 200
        patch_body = json.loads(r_patch.body.decode("utf-8"))
        assert patch_body["module"]["position"] == 0
        assert patch_body["module"]["notes"] == "Site separation along PC1"
        assert [m["module_id"] for m in patch_body["modules"]] == [
            m4["module_id"],
            m1["module_id"],
            m2["module_id"],
            m3["module_id"],
        ]

        # Unknown module PATCH/DELETE -> 404.
        assert (
            mw.dispatch(
                "PATCH",
                "/api/dashboard/modules/mod_missing",
                {"Content-Type": "application/json"},
                json.dumps({"notes": "x"}).encode(),
            ).status
            == 404
        )
        assert mw.dispatch("DELETE", "/api/dashboard/modules/mod_missing", {}).status == 404

        # DELETE one module compacts positions 0..2 and opens the 4th slot again.
        r_del = mw.dispatch("DELETE", f"/api/dashboard/modules/{m2['module_id']}", {})
        assert r_del.status == 200
        del_body = json.loads(r_del.body.decode("utf-8"))
        assert del_body["removed"] == m2["module_id"]
        assert [m["position"] for m in del_body["modules"]] == [0, 1, 2]

        st_refill, refill_body = _dispatch_json_post(
            mw,
            "/api/dashboard/modules",
            {
                "kind": "attribute_distribution",
                "target_id": "site_alpha_mri",
                "attribute_col": "age_years",
                "dist_mode": "ecdf",
            },
        )
        assert st_refill == 201
        assert len(refill_body["modules"]) == 4
        assert "ECDF / KM" in refill_body["module"]["title"]
    finally:
        mw.close()

    # Reopen persisted SQLite file: all 4 dashboard modules and edited notes survive!
    mw2 = LabBoardMiddleware(db_file)
    try:
        ws2 = json.loads(mw2.dispatch("GET", "/api/workspace", {}).body.decode("utf-8"))
        assert len(ws2["dashboard_modules"]) == 4
        assert ws2["dashboard_modules"][0]["notes"] == "Site separation along PC1"
        assert ws2["dashboard_modules"][1]["notes"] == "Strong negative slope across age."

        # Clear dashboard removes modules while preserving datasets.
        st_clr, clr_body = _dispatch_json_post(mw2, "/api/dashboard/clear", {})
        assert st_clr == 200
        assert clr_body["modules"] == []
        ws_after_clr = json.loads(mw2.dispatch("GET", "/api/workspace", {}).body.decode("utf-8"))
        assert len(ws_after_clr["datasets"]) == 3
        assert ws_after_clr["dashboard_modules"] == []

        # Workspace reset clears both datasets and dashboard modules.
        st_readd, _ = _dispatch_json_post(
            mw2,
            "/api/dashboard/modules",
            {
                "kind": "attribute_distribution",
                "target_id": "site_alpha_mri",
                "attribute_col": "age_years",
            },
        )
        assert st_readd == 201
        st_reset, reset_body = _dispatch_json_post(mw2, "/api/workspace/reset", {"confirm": True})
        assert st_reset == 200
        assert reset_body["workspace"]["datasets"] == []
        assert reset_body["workspace"]["dashboard_modules"] == []
    finally:
        mw2.close()


def test_dashboard_tab_packages_assoc_and_distribution_modules_up_to_four() -> None:
    """Headless DOM/SVG test verifying [00] Dashboard packaging, 4-cap, notes, and round-trip."""
    mw = LabBoardMiddleware(":memory:")
    try:
        assert _dispatch_json_post(mw, "/api/datasets/demo", {})[0] == 201
        ws_payload = json.loads(mw.dispatch("GET", "/api/workspace", {}).body.decode("utf-8"))

        alpha_vis = json.loads(
            mw.dispatch("GET", "/api/targets/site_alpha_mri/visibility?limit=1500", {}).body.decode(
                "utf-8"
            )
        )
        clin_vis = json.loads(
            mw.dispatch("GET", "/api/targets/clinical_assay/visibility?limit=1500", {}).body.decode(
                "utf-8"
            )
        )

        # Fetch exact full-dataset /model payloads used by [A] and [B] across two datasets.
        alpha_top_grp = alpha_vis["grouped_associations"][0]
        alpha_grp_url = (
            f"/api/targets/site_alpha_mri/model?mode=grouped"
            f"&x={alpha_top_grp['group_col']}&y={alpha_top_grp['measure_col']}"
        )
        alpha_grp_model = json.loads(mw.dispatch("GET", alpha_grp_url, {}).body.decode("utf-8"))
        alpha_pca_url = "/api/targets/site_alpha_mri/model?mode=pca"
        alpha_pca_model = json.loads(mw.dispatch("GET", alpha_pca_url, {}).body.decode("utf-8"))
        alpha_dist_col = alpha_vis["descriptor"]["measures"][0]["column_name"]
        alpha_dist_url = f"/api/targets/site_alpha_mri/model?mode=distribution&x={alpha_dist_col}"
        alpha_dist_model = json.loads(mw.dispatch("GET", alpha_dist_url, {}).body.decode("utf-8"))

        clin_top_grp = clin_vis["grouped_associations"][0]
        clin_grp_url = (
            f"/api/targets/clinical_assay/model?mode=grouped"
            f"&x={clin_top_grp['group_col']}&y={clin_top_grp['measure_col']}"
        )
        clin_grp_model = json.loads(mw.dispatch("GET", clin_grp_url, {}).body.decode("utf-8"))
        clin_lod_url = "/api/targets/clinical_assay/model?mode=distribution&x=analyte_lod_ug_ml"
        clin_lod_model = json.loads(mw.dispatch("GET", clin_lod_url, {}).body.decode("utf-8"))
        clin_crp_url = "/api/targets/clinical_assay/model?mode=distribution&x=biomarker_crp_mg_l"
        clin_crp_model = json.loads(mw.dispatch("GET", clin_crp_url, {}).body.decode("utf-8"))

        routes = {
            "/api/workspace": ws_payload,
            "/api/targets/site_alpha_mri/visibility": alpha_vis,
            "/api/targets/clinical_assay/visibility": clin_vis,
            alpha_grp_url: alpha_grp_model,
            alpha_pca_url: alpha_pca_model,
            alpha_dist_url: alpha_dist_model,
            clin_grp_url: clin_grp_model,
            clin_lod_url: clin_lod_model,
            clin_crp_url: clin_crp_model,
        }

        res = _run_node_frontend(
            routes,
            [
                {"action": "snapshot_dashboard", "name": "initial_empty"},
                # 1. Add [A] grouped association module from site_alpha_mri.
                {"action": "add_assoc_module", "name": "after_m1_assoc"},
                # Mutate [01] mode to PCA and verify M1 keeps its grouped snapshot intact!
                {"action": "select_assoc_mode", "name": "after_mode_pca", "mode": "pca"},
                # 2. Add [A] PCA module from site_alpha_mri.
                {"action": "add_assoc_module", "name": "after_m2_pca"},
                # Switch to clinical_assay (index 2 in demo study: alpha=0, beta=1, clinical=2).
                {"action": "click_target", "name": "switch_clinical", "index": 2},
                # 3. Add [B] Histogram module for <LOD censored attribute analyte_lod_ug_ml.
                {"action": "select_dist_col", "value": "analyte_lod_ug_ml"},
                {"action": "add_dist_module", "name": "after_m3_lod_hist"},
                # 4. Add [B] ECDF module for biomarker_crp_mg_l -> hits 4/4 cap!
                {"action": "select_dist_col", "value": "biomarker_crp_mg_l"},
                {"action": "select_dist_mode", "mode": "ecdf"},
                {"action": "add_dist_module", "name": "after_m4_ecdf_full"},
                # Edit notes on Module 1.
                {
                    "action": "edit_module_notes",
                    "name": "after_notes",
                    "index": 0,
                    "notes": "Confirmed site offset in grouped view.",
                },
                # Reorder Module 2 up to slot 0.
                {
                    "action": "click_module_action",
                    "name": "after_move_up",
                    "index": 1,
                    "label": "Move Up",
                },
                # Remove slot 1 (formerly M1) -> drops to 3/4 and re-enables Add buttons.
                {
                    "action": "click_module_action",
                    "name": "after_remove",
                    "index": 1,
                    "label": "Remove",
                },
                # Inspect [B] module (now slot 1: analyte_lod_ug_ml) back in [01].
                {
                    "action": "click_module_action",
                    "name": "after_inspect",
                    "index": 1,
                    "label": "Inspect in [01]",
                },
                # Clear all dashboard modules.
                {"action": "click_clear_dashboard", "name": "after_clear"},
            ],
            enable_dashboard_api=True,
        )

        by_name = {s["name"]: s for s in res["steps"]}

        # Initial state: [00] DASHBOARD active and empty with 0/4 slots.
        init_d = by_name["initial_empty"]["dashboard"]
        assert init_d["activeTabId"] == "tab-dashboard"
        assert init_d["emptyHidden"] is False
        assert init_d["gridHidden"] is True
        assert init_d["slotBadge"] == "0 / 4 MODULES"
        assert init_d["addAssocText"] == "+ Add to Dashboard (0/4)"
        assert init_d["addAssocDisabled"] is False

        # M1 packaged [A] grouped view: inference notes strip + SVG + summary table.
        d1 = by_name["after_m1_assoc"]["dashboard"]
        assert d1["emptyHidden"] is True
        assert d1["gridHidden"] is False
        assert d1["slotBadge"] == "1 / 4 MODULES"
        assert len(d1["cards"]) == 1
        c1 = d1["cards"][0]
        assert c1["kind"] == "pairwise_association"
        assert c1["inferenceHidden"] is False
        assert "Welch t" in c1["inferenceText"] or "ANOVA" in c1["inferenceText"]
        assert c1["hasSvg"] is True
        assert c1["detailsSummary"] == "View Accessible Association & Model Summary Table"
        assert c1["summaryTableRowCount"] >= 3

        # Switching [01] to PCA did NOT overwrite M1's grouped inference strip or chart.
        d_after_pca = by_name["after_mode_pca"]["dashboard"]
        assert d_after_pca["cards"][0]["svgTitleText"] == c1["svgTitleText"]

        # 4 modules across 2 targets: 2 [A] + 2 [B], unique SVG title IDs, buttons disabled at cap.
        d4 = by_name["after_m4_ecdf_full"]["dashboard"]
        assert d4["slotBadge"] == "4 / 4 MODULES"
        assert d4["statModules"] == "DASHBOARD: 4 / 4"
        assert d4["addAssocText"] == "Dashboard Full (4/4)"
        assert d4["addAssocDisabled"] is True
        assert d4["addDistText"] == "Dashboard Full (4/4)"
        assert d4["addDistDisabled"] is True
        assert len(d4["cards"]) == 4

        # Verify all 4 packaged SVG <title> IDs are non-null and unique across the dashboard!
        title_ids = [c["svgTitleId"] for c in d4["cards"]]
        assert all(title_ids)
        assert len(title_ids) == len(set(title_ids))

        # Verify M3 ([B] censored <LOD Histogram) packages 4 KPI boxes + histogram + summary table.
        c3 = d4["cards"][2]
        assert c3["kind"] == "attribute_distribution"
        assert [k["label"] for k in c3["kpis"]] == [
            "TOTAL ROWS",
            "VALID NON-NULL",
            "EXPLICIT ZERO (=0)",
            "MISSING (NULL)",
        ]
        assert c3["kpis"][0]["value"] == "30"
        assert "Censored" in c3["figcaption"]
        assert c3["detailsSummary"] == "View Accessible Distribution & Integrity Summary Table"
        assert c3["summaryTableRowCount"] >= 8

        # Verify M4 ([B] ECDF for biomarker_crp with explicit zeros = 2 and NULL = 1).
        c4 = d4["cards"][3]
        assert c4["kind"] == "attribute_distribution"
        assert c4["kpis"][2]["value"] == "2"  # EXPLICIT ZERO (=0)
        assert c4["kpis"][3]["value"] == "1"  # MISSING (NULL)
        assert "ECDF" in c4["figcaption"] or "Kaplan–Meier" in c4["figcaption"]

        # Verify notes PATCH persisted on M1.
        d_notes = by_name["after_notes"]["dashboard"]
        assert d_notes["cards"][0]["notesValue"] == "Confirmed site offset in grouped view."
        assert any(
            req["method"] == "PATCH"
            and req["body"].get("notes") == "Confirmed site offset in grouped view."
            for req in res["dashboardRequests"]
        )

        # Verify Move Up swapped M2 into slot 0.
        d_moved = by_name["after_move_up"]["dashboard"]
        assert d_moved["cards"][0]["moduleId"] == d4["cards"][1]["moduleId"]
        assert d_moved["cards"][0]["heading"].startswith("[M1]")

        # Verify Remove drops back to 3/4 and re-enables Add buttons.
        d_rem = by_name["after_remove"]["dashboard"]
        assert d_rem["slotBadge"] == "3 / 4 MODULES"
        assert d_rem["addAssocText"] == "+ Add to Dashboard (3/4)"
        assert d_rem["addAssocDisabled"] is False
        assert d_rem["addDistDisabled"] is False

        # Verify Inspect in [01] switches active tab to tab-graphs.
        d_insp = by_name["after_inspect"]["dashboard"]
        assert d_insp["activeTabId"] == "tab-graphs"

        # Verify Clear Dashboard empties all slots cleanly.
        d_clr = by_name["after_clear"]["dashboard"]
        assert d_clr["slotBadge"] == "0 / 4 MODULES"
        assert d_clr["emptyHidden"] is False
        assert d_clr["gridHidden"] is True
        assert d_clr["cards"] == []
    finally:
        mw.close()
