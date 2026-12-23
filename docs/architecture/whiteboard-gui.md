# Architecture: Local Whiteboard & Dark Visibility GUI

**Status:** Implemented (`labboard_fabric.server`, `labboard_fabric.visibility_engine`, `labboard_fabric.visibility_api`, `labboard_fabric.static`)  
**Scope:** Zero-dependency local HTTP middleware, vectorized NumPy visibility analytics, multi-format drag-and-drop ingestion with blocking progress modal, monochrome structural UI with primary-color visual aids, and Align/Link graphical diagnostics.  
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

## 3. Middleware API Surface & Vectorized Engine (`server.py`, `visibility_api.py`, `visibility_engine.py`)

`visibility_engine.py` replaces row-by-row Python loops with vectorized NumPy matrix computations for Pearson `r`, tie-adjusted Spearman `ρ`, OLS regression, grouped `η²`, and histograms, reducing `10,000 × 25` mixed-table `GET /visibility` latency from `1,569 ms` to `66 ms` (`49 ms` NULL-free; ~`24×` speedup). `/api/workspace` caches alignment and link suggestions (`23.6 ms` → `1.2 ms`) and invalidates on workspace mutation.

| Method & Path | Purpose | Status Codes |
| :--- | :--- | :--- |
| `GET /` · `GET /static/<asset>` | Serves `index.html`, `styles.css`, and `app.js` with directory-traversal protection. | `200`, `404` |
| `GET /api/health` | Reports server readiness, dataset/view counts, and supported extensions. | `200` |
| `GET /api/workspace` | Returns datasets, organized views, cached alignment/link suggestions, and recent `IngestionMetrics`. | `200` |
| `POST /api/datasets/upload` | Accepts multi-file `multipart/form-data` (`.csv`, `.tsv`, `.tab`, `.xlsx`, `.xlsm`, `.json`, `.jsonl`, `.ndjson`, `.gz`), auto-pairs `*_sidecar.json` and BIDS stem sidecars, supports `include_suggestions=false` during sequential multi-file batches, enforces upload byte caps (`64 MiB`), and returns `IngestionMetrics`. | `201`, `400`, `413` |
| `POST /api/datasets/demo` | Loads a deterministic 3-file multi-site MRI + clinical assay study for immediate exploration. | `201` |
| `GET /api/views/upset` | Returns an exclusive UpSet-style entity-ID overlap partition across cataloged datasets (`compute_entity_overlap_upset`), reporting `match_mode` (`canonical`/`normalized`/`exact`), `total_union_entities`, and sample entity IDs. | `200` |
| `GET /api/targets/<id>/visibility` | Vectorized full-dataset `numeric_associations` (Pearson `r`, Spearman `ρ`, OLS `slope`/`intercept`, log-scale hints, plus aligned `source_trends`/`simpson_paradox`/`points` and linked `is_cross_link`/`origin_sides`), `grouped_associations`, `temporal_associations`, `categorical_associations` (Cramér's `V`), `histograms` (including `<LOD` numeric subsets), bounded preview rows (default `500`, cap `1,500`), and view-specific `alignment_diagnostics` / `linkage_diagnostics`. | `200`, `404` |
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

1. **[A] Pairwise Association Graph:** Automatically ranks and plots the strongest associations computed over all rows using primary-color series encodings paired with geometric shapes:
   - *Group × Measure:* Separated vertical lanes with deterministic point spread offset beside a crisp `Mean` bar and `±1 SD` T-whisker. Supports discrete groupable integer measures (e.g., `quality` grades) and top-10-of-`K` high-cardinality dimensions.
   - *Measure × Measure (Scatter):* Clean L-axis scatter with primary-color + shape series (`●`, `□`, `△`, `◇`, `+`, `×`) for stratification, Spearman `ρ` alongside Pearson `r`, optional `Log X` / `Log Y` toggles when positive spans exceed `50×`, toggleable OLS trend lines, and expandable semantic summary `<table>`. On aligned views, plots per-source points and regression lines and flags `[SIMPSON !]` when pooled and within-source trends diverge. On linked views, provides an `All Pairs` / `Cross-Link Only` filter and `[CROSS-LINK]` badge for associations spanning left and right tables.
   - *Temporal / Trend:* Ordered time or year axis (`is_temporal_axis`) plotting primary-colored group or overall mean trends with points.
   - *Category × Category:* High-contrast contingency view with Cramér's `V` when inspecting categorical pairs.
2. **[R] Relational Diagnostics & Provenance (Aligned & Linked Views):**
   - *Aligned Views (`aligned_union`):* Displays **SuperPlot Source Lanes** (per-source distribution summaries and scale-shift warnings without silent unit conversion) alongside the alignment schema coverage matrix.
   - *Linked Views (`entity_link`):* Displays the **Bipartite Link Match / Fan-Out Bar** (matched, non-null orphan, and NULL-key counts plus row multiplier and multiplicity histogram) and the **Attrition Bias Inspector** comparing matched vs. unmatched left-row distributions (collapsing `1:N` fan-out first so repeated rows do not skew attrition checks) with `[ATTRITION !]` badges when standardized shifts exceed threshold.
3. **[B] Attribute Distribution & 0 / NULL Integrity:** Separates `TOTAL ROWS`, `VALID NON-NULL`, `EXPLICIT ZERO (=0)`, and `MISSING (NULL)` in boxed counters alongside a full-dataset histogram (with true-scaled median marker and `<LOD` `censored_numeric_summary` support) or horizontal frequency bar chart.
4. **[C] Completeness & Cross-File Associations:** Displays per-attribute completeness bars (with per-dataset coverage on aligned/linked views) plus ranked cross-file alignment and entity-link candidates feeding into `[03] ALIGN & LINK`.
5. **[03] Align & Link Visual Diagnostics:** Renders the **Entity Overlap UpSet Matrix** (`/api/views/upset`) showing exact exclusive cohort intersections across datasets, the **Schema Alignment Matrix** (highlighting aligned coverage, `[UNIT !]` conflicts, `[TYPE ↑]` promotions, `[<LOD]` tokens, and `[EXCL]` machine-exclusive columns), and the **Bipartite Link Accounting & Fan-Out Preview** before view creation.
6. **Compact Upload, Blocking Progress Modal & Collapsible `Logs & Diagnostics`:** `[00]` uses a single-row `Choose files` bar (auto-loading multi-sheet workbooks and pairing BIDS sidecars under the blocking `<dialog>` progress modal), and all ingestion telemetry, `<LOD` coercion warnings, unit-conflict alerts, and join diagnostics consolidate into one collapsible bottom `Logs & Diagnostics` drawer that auto-opens on errors.
