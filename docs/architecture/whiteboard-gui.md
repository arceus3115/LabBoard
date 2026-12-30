# Architecture: Local Whiteboard & Dark Visibility GUI

**Status:** Implemented (`labboard_fabric.server`, `labboard_fabric.stats_models`, `labboard_fabric.visibility_engine`, `labboard_fabric.visibility_api`, `labboard_fabric.static`)  
**Scope:** Zero-dependency local HTTP middleware, vectorized NumPy visibility analytics, pure-NumPy statistical modeling engine, multi-format drag-and-drop ingestion with blocking progress modal, monochrome structural UI with primary-color visual aids, and Align/Link graphical diagnostics.  
**Related Docs:** [Data-Agnostic Fabric Architecture](data-agnostic-fabric.md) · [Ingestion Benchmarks](../performance/ingestion-benchmarks.md) · [AGENTS.md](../../AGENTS.md)

---

## 1. Design Goals & Local-First Security Boundary

LabBoard's basic GUI bridges `FabricWorkspace` and visual inspection with zero extra Python or Node runtime dependencies:

- **Zero External Dependencies:** Powered exclusively by Python 3.12+ stdlib (`http.server.ThreadingHTTPServer`, `email.parser.BytesParser`, `threading.RLock`) alongside `labboard_fabric` (`sqlite3`, `numpy`, `pydantic`, `openpyxl`).
- **Strict Localhost Isolation:** Binds to `127.0.0.1` by default and emits strict response headers (`Content-Security-Policy: default-src 'self'; connect-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`). Static assets contain zero external URLs or inline event handlers.
- **Monochrome Structural Base + Primary-Color Visual Aid Layer:** All layout chrome, borders, text, and tables use strict grayscale `--bw-*` tokens (`R == G == B`) across **Whiteboard (Light)** and **Dark** themes (`prefers-color-scheme`, `light-dark()`, Forced Colors Mode, and a 1-click theme toggle). Data marks, progress fills, and diagnostic callouts use an approved primary-color token layer (`--accent-blue`, `--accent-red`, `--accent-yellow`, `--series-1..6`) always paired with non-color encodings (geometric shapes `● □ △ ◇ + ×`, dashed patterns, and bracketed text badges such as `[UNIT !]`, `[EXCL]`, `[SIMPSON !]`, `[CROSS-LINK]`, and `[ATTRITION !]`).
- **Blocking Native Loading Modal (`<dialog>` + `<progress>`):** File uploads, demo loading, initial workspace sync, and view materialization open a top-layer `<dialog id="loading-modal" closedby="none">` via `showModal()`, guarded against `Escape`/`cancel` dismissal while busy, with a native `<progress id="loading-progress">` bar, an explicit `Cancel` button (`AbortController` + `POST /api/operations/cancel` SQLite query interrupt, plus `pagehide` beacon cleanup on browser refresh), and an external polite `#sr-announcer` live region. Multi-file drops upload sequentially (pairing BIDS `*_sidecar.json` units) with `include_suggestions=false` on intermediate files to keep progress responsive.
- **Siloed Components & High-Contrast Graphs:** Every visual module sits inside its own thick-bordered (`2px`) frame with generous whitespace, zero background gridlines, zero alpha-blended overlapping washes, and distinct geometric markers (`●`, `□`, `△`, `◇`, `+`, `×`) paired with expandable semantic data `<table>` alternatives.

---

## 2. Launching the Local GUI

Start the local server directly from the repository root or after `pip install -e .`:

```bash
# Run directly without installing
PYTHONPATH=src python3 -m labboard_fabric --port 8765 --open-browser

# Or via the console script after `pip install -e .`
labboard-ui --port 8765 --load-demo --open-browser

# Persist catalog to a local SQLite database file
PYTHONPATH=src python3 -m labboard_fabric --db local-data/study.sqlite
```

---

## 3. Middleware API Surface, Vectorized Engine & Modeling Core (`server.py`, `stats_models.py`, `visibility_api.py`, `visibility_engine.py`)

`visibility_engine.py` replaces row-by-row Python loops with vectorized NumPy matrix computations (with two-pass subset-centered refinement preventing catastrophic cancellation on high-offset values like `1e9 + δ`) for Pearson `r`, tie-adjusted Spearman `ρ`, OLS regression, grouped `η²`, and histograms, reducing `10,000 × 25` mixed-table `GET /visibility` latency from `1,569 ms` to `~66 ms`. `stats_models.py` provides pure-NumPy / stdlib `math` statistical modeling (special functions, bivariate regressions & curves, group hypothesis tests, Kaplan–Meier/ECDF, univariate moments, and standardized 2D PCA) with zero new runtime dependencies. `/api/workspace` caches alignment and link suggestions (`23.6 ms` → `1.2 ms`) and invalidates on workspace mutation.

| Method & Path | Purpose | Status Codes |
| :--- | :--- | :--- |
| `GET /` · `GET /static/<asset>` | Serves `index.html`, `styles.css`, and `app.js` with directory-traversal protection. | `200`, `404` |
| `GET /api/health` | Reports server readiness, dataset/view counts, and supported extensions. | `200` |
| `GET /api/workspace` | Returns datasets, organized views, persisted `[00] Dashboard` modules (`max_dashboard_modules: 4`), cached alignment/link suggestions, and recent `IngestionMetrics`. | `200` |
| `GET /api/dashboard/modules` | Lists persisted `[00] Dashboard` modules in display order alongside `max_modules` (`4`). | `200` |
| `POST /api/dashboard/modules` | Packages and persists a `[00] Dashboard` module from `[A]` (`pairwise_association`) or `[B]` (`attribute_distribution`), validating target/columns and enforcing the 4-module cap (`DashboardLimitError`). | `201`, `400`, `404`, `409` |
| `PATCH /api/dashboard/modules/<id>` | Updates a persisted dashboard module's `notes`, `title`, and/or `position` (display order). | `200`, `400`, `404` |
| `DELETE /api/dashboard/modules/<id>` | Removes a persisted dashboard module and compacts remaining slot positions (`0..k-1`). | `200`, `404` |
| `POST /api/dashboard/clear` | Clears all `[00] Dashboard` modules without removing ingested datasets or organized views. | `200` |
| `POST /api/datasets/upload` | Accepts multi-file `multipart/form-data` (`.csv`, `.tsv`, `.tab`, `.xlsx`, `.xlsm`, `.json`, `.jsonl`, `.ndjson`, `.gz`), auto-pairs `*_sidecar.json` and BIDS stem sidecars, supports `include_suggestions=false` during sequential multi-file batches, enforces upload byte caps (`64 MiB`), and returns `IngestionMetrics`. | `201`, `400`, `413` |
| `POST /api/datasets/demo` | Loads a deterministic 3-file multi-site MRI + clinical assay study for immediate exploration. | `201` |
| `GET /api/views/upset` | Returns an exclusive UpSet-style entity-ID overlap partition across cataloged datasets (`compute_entity_overlap_upset`), reporting `match_mode` (`canonical`/`normalized`/`exact`), `total_union_entities`, and sample entity IDs. | `200` |
| `GET /api/targets/<id>/visibility` | Vectorized full-dataset `numeric_associations` (Pearson `r`, `r_squared`, `p_value`, Spearman `ρ`, OLS `slope`/`intercept`, log-scale hints, plus aligned `source_trends`/`source_adjusted` ANCOVA/`simpson_paradox`/`points` and linked `is_cross_link`/`origin_sides`/`pseudoreplication_warning`/`entity_level_r`), `grouped_associations` (with `p_value` and `censored_warning`), `temporal_associations`, `categorical_associations` (`chi2`, `dof`, `p_value`, Cramér's `V`, `low_expected_warning`), `histograms` (including `<LOD` numeric subsets), bounded preview rows (default `500`, cap `1,500`), and view-specific `alignment_diagnostics` / `linkage_diagnostics`. | `200`, `404` |
| `GET /api/targets/<id>/model` | On-demand full-dataset modeling (`mode=scatter\|grouped\|temporal\|categorical\|pca\|distribution`) backing `[A]` and `[B]` over 100% of SQLite rows with stratified point sampling, multi-model regressions (`OLS`, `Theil–Sen`, centered QR `Quadratic`/`Cubic`, `Log-Linear`, `Power Law`, `Exponential`, `LOWESS`, Levenberg–Marquardt `4PL` with convergence gate, AIC ranking, Breusch–Pagan residuals, `18×14` 2D density grid), group inference (`Welch t`, `Mann–Whitney U`, `One-way`/`Welch ANOVA`, `Kruskal–Wallis H`, Holm–Bonferroni post-hoc, Silverman KDE violins), temporal `95% CI` & `Δy/Δt`, categorical standardized Pearson residuals, 2D SVD PCA biplot, and exact Kaplan–Meier / ECDF with Greenwood `95% CI`. | `200`, `400`, `404` |
| `GET /api/targets/<id>/rows` | Paginated raw or organized rows with `_lb_dataset_id` and `_lb_source_row` provenance. | `200`, `404` |
| `POST /api/views/align/plan` | Runs transitive multi-dataset alignment planning (`plan_alignment`), separating unit-compatible concepts from `unit_conflicts`, returning `schema_matrix`, and allocating a unique `view_id`. | `200`, `400`, `404` |
| `POST /api/views/align` | Materializes an explicit `AlignmentSpec` or 1-click auto-aligned multi-dataset `UNION ALL` view (`auto_align_datasets`), enforcing `UnitConflictError` gating. | `201`, `400`, `409` |
| `POST /api/views/link/plan` | Runs auto-preconditioned link planning (`plan_entity_link`), discovering single, composite, normalized, or canonical-ID keys with full `LinkDiagnostics` (including null vs. orphan key accounting, `key_match_breakdown`, `multiplicity_buckets`, `row_multiplier`). | `200`, `400`, `404` |
| `POST /api/views/link/preview` | Computes pre-materialization `LinkDiagnostics` (`1:1`, `N:1`, `1:N`, `M:N`, coverage, null vs. orphan keys, multiplicity histogram, unmatched samples) for an explicit `EntityLinkSpec`. | `200`, `400`, `404` |
| `POST /api/views/link` | Materializes an explicit `EntityLinkSpec` or 1-click auto-linked view (`create_auto_linked_view`), blocking `M:N` fan-out (`LinkIntegrityError`) unless overridden and enforcing a `250,000`-row `M:N` Cartesian safety cap. | `201`, `400`, `409` |
| `POST /api/operations/cancel` | Interrupts any active SQLite query (`sqlite3.Connection.interrupt()`) without blocking on the workspace lock so cancelled modals or browser reloads never wedge the server. | `200` |
| `POST /api/workspace/reset` | Interrupts any active query first, then clears an ephemeral `:memory:` workspace (requires `confirm=true` for file-backed SQLite catalogs). | `200`, `400` |

---

## 4. Site Visibility Graph Modules & Workspace Shell

0. **[00] User Dashboard (Up to 4 Packaged Modules):** User-driven home tab storing up to `4` persistent modules in SQLite (`_lb_dashboard_modules`) arranged in a 2-column responsive whiteboard grid (`1` column below `980px`). Each module is packaged directly from `[01] VISIBILITY GRAPHS` via **`+ Add to Dashboard (X/4)`** (`Dashboard Full (4/4)` when capped) and carries independent target/configuration state, **`Inspect in [01]`** round-tripping, **`Move Up` / `Move Down`** slot reordering, **`Remove`** / **`Clear Dashboard`**, and an auto-saving **`Notes`** `<textarea>`:
   - *Packaged `[A]` Pairwise Association Module (`pairwise_association`):* Captures the active target, mode (`Group × Measure`, `Measure × Measure`, `Temporal / Trend`, `Category × Category`, `Multivariate PCA`), axes, stratification, trend/error settings, log scales, and diagnostic toggles, packaging the `.inference-strip` group of statistical/diagnostic notes, the SVG graph + `<figcaption>`, and the expandable `View Accessible Association & Model Summary Table` (plus Holm–Bonferroni pairwise post-hoc contrasts when present).
   - *Packaged `[B]` Inspected Attribute Module (`attribute_distribution`):* Captures the active target, inspected attribute, and view mode (`Histogram` or `ECDF / Kaplan–Meier`), packaging the 4 cell-integrity KPI counters (`TOTAL ROWS`, `VALID NON-NULL`, `EXPLICIT ZERO (=0)`, `MISSING (NULL)`), the distribution SVG + `<figcaption>`, and the expandable `View Accessible Distribution & Integrity Summary Table`.
1. **[A] Pairwise Association & Statistical Modeling Graph:** Backed on demand by full-dataset `GET /api/targets/<id>/model` (eliminating first-1,500-row truncation and swapped-axis mismatches) with an inline `#assoc-inference-strip`, **`+ Add to Dashboard`** module packaging, and expandable semantic summary & Holm–Bonferroni post-hoc `<table>`s:
   - *Group × Measure:* Separated vertical lanes with deterministic point spread paired with selectable `Mean ± 95% CI`, `Mean ± 1 SD`, `Mean ± 1 SEM`, or `Violin KDE + IQR Box` overlays (KDE suppressed when `n < 4` or constant), inline `Welch t` / `Mann–Whitney U` / `One-way ANOVA` / `Welch ANOVA` / `Kruskal–Wallis H` inference badges, variance-ratio and small-`n` flags, and Holm–Bonferroni pairwise post-hoc contrasts.
   - *Measure × Measure (Scatter):* Full-dataset stratified scatter with interactive **Trend Model** switcher (defaulting to baseline `OLS Linear`, plus `Theil–Sen Robust`, `Quadratic`, `Cubic`, `LOWESS`, `Log-Linear`, `Power Law`, `Exponential`, `4PL Dose-Response`, and `None`), hatched `95% CI` / IQR bands, `4PL` `[EC50]` target marker & foreground badge clamped cleanly inside the plot frame (dashed when `EC50` is extrapolated off-scale), `Residuals vs. Fitted` diagnostic toggle (zero spine, `±2 SD` rails, `|z| > 3` outlier triangles, Breusch–Pagan heteroscedasticity check), `2D Density Grid` toggle (`N >= 800`), source-adjusted ANCOVA partial `r`, `[SIMPSON !]` / `[PSEUDOREPLICATION 1:N]` / `[<LOD CENSORED]` badges, and an AIC-ranked multi-model comparison table.
   - *Temporal / Trend:* Ordered time or year axis (`is_temporal_axis`) plotting primary-colored series means with hatched `95% CI` envelopes, Spearman trend `ρ` + `p`, and a `Rate of Change (Δy/Δt)` first-difference velocity toggle.
   - *Category × Category:* Monochrome hatched stacked breakdown with `χ²`, `dof`, `p`, Cramér's `V`, `[SPARSE CELLS E<5]` warning, and a `2D Residual Heatmap` toggle marking standardized Pearson residuals (`z >= +2` solid blue, `z <= -2` dashed red).
   - *Multivariate PCA:* Standardized complete-case 2D SVD PCA biplot (when `>= 3` numeric measures exist) showing PC1/PC2 variance ratios, group-stratified scores, and toggleable attribute loading vectors.
2. **[R] Relational Diagnostics & Provenance (Aligned & Linked Views):**
   - *Aligned Views (`aligned_union`):* Displays **SuperPlot Source Lanes** (per-source distribution summaries and scale-shift warnings without silent unit conversion) alongside the alignment schema coverage matrix.
   - *Linked Views (`entity_link`):* Displays the **Bipartite Link Match / Fan-Out Bar** (matched, non-null orphan, and NULL-key counts plus row multiplier and multiplicity histogram) and the **Attrition Bias Inspector** comparing matched vs. unmatched left-row distributions (collapsing `1:N` fan-out first so repeated rows do not skew attrition checks) with `[ATTRITION !]` badges when standardized shifts exceed threshold.
3. **[B] Attribute Distribution & 0 / NULL Integrity:** Separates `TOTAL ROWS`, `VALID NON-NULL`, `EXPLICIT ZERO (=0)`, and `MISSING (NULL)` in boxed counters alongside a `Histogram` vs. `ECDF / Kaplan–Meier` toggle (exact step curve with dashed Greenwood `95% CI`, `+` right-censoring ticks, median survival reference, skewness, excess kurtosis, Jarque–Bera normality `p`, and IQR outlier count), an expandable semantic distribution summary `<table>`, and **`+ Add to Dashboard`** module packaging.
4. **[C] Completeness & Cross-File Associations:** Displays per-attribute completeness bars (with per-dataset coverage on aligned/linked views) plus ranked cross-file alignment and entity-link candidates feeding into `[03] ALIGN & LINK`.
5. **[03] Align & Link Visual Diagnostics:** Renders the **Entity Overlap UpSet Matrix** (`/api/views/upset`) showing exact exclusive cohort intersections across datasets, the **Schema Alignment Matrix** (highlighting aligned coverage, `[UNIT !]` conflicts, `[TYPE ↑]` promotions, `[<LOD]` tokens, and `[EXCL]` machine-exclusive columns), and the **Bipartite Link Accounting & Fan-Out Preview** before view creation.
6. **Compact Upload, Blocking Progress Modal & Collapsible `Logs & Diagnostics`:** The top `INGEST DATA FILES` bar uses a single-row `Choose files` bar (auto-loading multi-sheet workbooks and pairing BIDS sidecars under the blocking `<dialog>` progress modal), and all ingestion telemetry, `<LOD` coercion warnings, unit-conflict alerts, and join diagnostics consolidate into one collapsible bottom `Logs & Diagnostics` drawer that auto-opens on errors.
