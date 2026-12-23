# Architecture: Local Whiteboard & Terminal Visibility GUI

**Status:** Implemented (`labboard_fabric.server`, `labboard_fabric.static`)  
**Scope:** Zero-dependency local HTTP middleware, multi-format drag-and-drop ingestion, high-contrast black-and-white terminal/whiteboard UI, and siloed SVG site visibility graphs.  
**Related Docs:** [Data-Agnostic Fabric Architecture](data-agnostic-fabric.md) · [Ingestion Benchmarks](../performance/ingestion-benchmarks.md) · [AGENTS.md](../../AGENTS.md)

---

## 1. Design Goals & Local-First Security Boundary

LabBoard's basic GUI bridges `FabricWorkspace` and visual inspection with zero extra Python or Node runtime dependencies:

- **Zero External Dependencies:** Powered exclusively by Python 3.12+ stdlib (`http.server.ThreadingHTTPServer`, `email.parser.BytesParser`, `threading.RLock`) alongside `labboard_fabric` (`sqlite3`, `numpy`, `pydantic`, `openpyxl`).
- **Strict Localhost Isolation:** Binds to `127.0.0.1` by default and emits strict response headers (`Content-Security-Policy: default-src 'self'; connect-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`). Static assets contain zero external URLs or inline event handlers.
- **Strict Monochrome Terminal / Whiteboard Clarity:** Uses pure black-and-white tokens (`#000000`–`#ffffff`, zero chromatic hues) supporting both **Whiteboard (Light)** and **Terminal (Dark)** modes, `prefers-color-scheme`, Forced Colors Mode, and a 1-click polarity toggle.
- **Siloed Components & High-Contrast Graphs:** Every visual module sits inside its own thick-bordered (`2px`) frame with generous whitespace, zero background gridlines, zero alpha-blended overlapping washes, and distinct geometric markers (`●`, `□`, `△`, `◇`).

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

## 3. Middleware API Surface (`src/labboard_fabric/server.py`)

| Method & Path | Purpose | Status Codes |
| :--- | :--- | :--- |
| `GET /` · `GET /static/<asset>` | Serves `index.html`, `styles.css`, and `app.js` with directory-traversal protection. | `200`, `404` |
| `GET /api/health` | Reports server readiness, dataset/view counts, and supported extensions. | `200` |
| `GET /api/workspace` | Returns datasets, organized views, alignment/link suggestions, and recent `IngestionMetrics`. | `200` |
| `POST /api/datasets/upload` | Accepts multi-file `multipart/form-data` (`.csv`, `.tsv`, `.tab`, `.xlsx`, `.xlsm`, `.json`, `.jsonl`, `.ndjson`, `.gz`), auto-pairs `*_sidecar.json`, enforces upload byte caps (`64 MiB`), and returns `IngestionMetrics`. | `201`, `400`, `413` |
| `POST /api/datasets/demo` | Loads a deterministic 3-file multi-site MRI + clinical assay study for immediate exploration. | `201` |
| `GET /api/targets/<id>/visibility` | Returns `OrganizedViewDescriptor`, plot rows, ranked `numeric_associations` (Pearson `r`, OLS `slope`/`intercept`, excluded `NULL` count), and ranked `grouped_associations` (`Mean`, sample `SD`, `Median`, `η²`). | `200`, `404` |
| `GET /api/targets/<id>/rows` | Paginated raw or organized rows with `_lb_dataset_id` and `_lb_source_row` provenance. | `200`, `404` |
| `POST /api/views/align` | Materializes an explicit `AlignmentSpec` (`UNION ALL`), enforcing `UnitConflictError` gating. | `201`, `400`, `409` |
| `POST /api/views/link/preview` | Computes pre-materialization `LinkDiagnostics` (`1:1`, `N:1`, `1:N`, `M:N`, coverage, unmatched samples). | `200`, `400`, `404` |
| `POST /api/views/link` | Materializes an explicit `EntityLinkSpec` (`LEFT`/`INNER JOIN`), blocking `M:N` fan-out (`LinkIntegrityError`) unless overridden. | `201`, `400`, `409` |
| `POST /api/workspace/reset` | Clears an ephemeral `:memory:` workspace (requires `confirm=true` for file-backed SQLite catalogs). | `200`, `400` |

---

## 4. Site Visibility Graph Modules

1. **[A] Pairwise Association Graph:** Automatically ranks and plots the strongest basic associations:
   - *Group / Site × Measure:* Separated vertical lanes with deterministic point spread offset beside a crisp `Mean` bar and `±1 SD` T-whisker.
   - *Measure × Measure (Scatter):* Clean L-axis scatter with distinct geometric marker shapes (`●`, `□`, `△`, `◇`) for stratification, toggleable dashed OLS trend line (withheld when constant or `n < 3`), static hover/focus readout strip, and expandable semantic summary `<table>`.
2. **[B] Attribute Distribution & 0 / NULL Integrity:** Separates `TOTAL ROWS`, `VALID NON-NULL`, `EXPLICIT ZERO (=0)`, and `MISSING (NULL)` in boxed counters alongside a gapped monochrome histogram or horizontal frequency bar chart and `[!] INTEGRITY NOTE` boxes for `<LOD` or 64-bit integer warnings.
3. **[C] Completeness & Cross-File Associations:** Displays segmented black-and-white per-attribute completeness bars (with per-dataset coverage on aligned/linked views) plus ranked cross-file alignment and entity-link candidates feeding directly into `[03] ALIGN & LINK`.
