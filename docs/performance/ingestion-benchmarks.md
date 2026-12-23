# Performance: LabBoard Data Fabric Ingestion Benchmarks

**Status:** Measured Baseline & Optimization Report (`labboard_fabric`)  
**Runner:** `PYTHONPATH=src python3 scripts/benchmark_ingestion.py --repeats 3`  
**Related Docs:** [Data-Agnostic Fabric Architecture](../architecture/data-agnostic-fabric.md) · [Heterogeneous Data Fabric Research](../research/heterogeneous-data-fabric.md) · [AGENTS.md](../../AGENTS.md)

---

## 1. Performance Metrics Definition (`IngestionMetrics`)

Every `register_file_with_metrics` / `register_bytes_with_metrics` call produces a frozen Pydantic `IngestionMetrics` contract capturing four quantitative dimensions:

| Metric | Unit | What It Measures |
| :--- | :--- | :--- |
| **`decode_parse_ms`** | `ms` | File/stream decompression, encoding decode, delimiter/JSON/XLSX parsing, preamble extraction, and SHA-256 hashing. |
| **`type_inference_ms`** | `ms` | Cell semantic classification, leading-zero protection, 64-bit integer bounds, mixed-token preservation, and unit/sidecar resolution. |
| **`sqlite_load_ms`** | `ms` | `CREATE TABLE raw__*` DDL and bulk parameterized `executemany` insertion. |
| **`catalog_profile_ms`** | `ms` | Batched SQLite aggregates, `COUNT(*) OVER ()` distinct/top-value queries, NumPy quantiles, and `DashboardRole` classification. |
| **`total_ms`** | `ms` | End-to-end wall-clock registration latency (`time.perf_counter()`). |
| **`rows_per_second`** / **`cells_per_second`** / **`mib_per_second`** | rate | End-to-end throughput across row, cell, and payload-byte dimensions. |
| **`sqlite_query_count`** | count | Logical SQLite statements executed during registration and profiling (`executemany` counted as 1 batch statement). |
| **`peak_memory_mib`** / **`memory_amplification_ratio`** | `MiB` / ratio | Peak Python heap allocation (`tracemalloc`, measured in an isolated pass so it does not skew latency) and ratio relative to `input_bytes`. |

---

## 2. Before vs. After Optimization (`10,000 × 25` Mixed CSV)

Measured on macOS, Python `3.13.12`, NumPy `2.5.0`, Pydantic `2.12.4`, `openpyxl 3.1.5` (SQLite `:memory:`):

| Metric (`csv_10k_mixed`, `2,051.2 KiB`) | Pre-Optimization Baseline | Optimized (`feat/fabric-ingestion-optimization`) | Improvement |
| :--- | ---: | ---: | ---: |
| **Parse + Type Inference (`ingest_file`)** | `923.0 ms` | `81.1 ms` (`19.1 + 62.0`) | **11.4× faster** |
| **End-to-End `register_file` (`total_ms`)** | `1,684.4 ms` | **`229.5 ms`** | **7.3× faster** |
| **SQLite Profiling & Load Queries** | `96` | **`54`** | **43.8% fewer queries** |
| **Peak Python Heap (`tracemalloc`)** | `45.20 MiB` | **`28.58 MiB`** | **36.8% less RAM** |
| **XLSX `5,000 × 15` Parse (`ingest_file`)** | `259.3 ms` | `89.6 ms` (`5,000 × 10`, 2 sheets) | **2.9× faster, 2.19 MiB peak** |

### Root Causes Eliminated

1. **Eager Temporal List Comprehension (`ingest.py`):** Previously `_infer_column_and_values` built `[_parse_temporal_value(v) for v in non_null]` across all `N` rows on every integer, float, and text column. Short-circuiting on the first cell rejects non-temporal columns in $O(1)$.
2. **Duplicate String Stripping & Triple Float Parsing (`ingest.py`):** Normalized tokens are now stripped once and parsed as floats in a single pass that simultaneously gathers mixed-token warning samples (`<LOD`, `ND`).
3. **Intermediate Row-Dict Allocation (`ingest.py` + `catalog.py`):** `ParsedDataset` stores columnar tuples (`column_values`) and materializes `.rows` lazily on access. `FabricCatalog` streams `(dataset_id, row_idx, *values)` directly into `executemany` via `zip(*column_values)`.
4. **Streaming `openpyxl` (`ingest.py`):** Workbooks open with `openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)` from already-read bytes, avoiding full XML cell DOM trees and duplicate disk reads.
5. **Batched SQLite Scans & Single-Sort NumPy Quantiles (`catalog.py`):** `COUNT(*)`, per-column `COUNT(col)`, and numeric zero counts execute in one 64-column chunked query; `COUNT(*) OVER ()` folds `n_distinct` into the existing `GROUP BY` top-values query; raw unboxed tuples feed `np.fromiter` + one `np.percentile(finite, (25.0, 50.0, 75.0))` sort instead of three separate sorts.

---

## 3. Full Multi-Format Suite Measurements (`--repeats 3`, median)

| Workload | Rows x Cols | Size (KiB) | Parse (ms) | Infer (ms) | SQLite Load (ms) | Profile (ms) | Total (ms) | Rows/s | SQL Queries | Peak Mem (MiB) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `csv_10k_mixed` | 10,000 x 25 | 2,051.2 | 19.1 | 62.0 | 10.7 | 134.0 | **229.5** | 43,568 | 54 | 28.58 |
| `tsv_gz_5k` | 5,000 x 16 | 93.7 | 5.3 | 17.8 | 3.7 | 37.8 | **65.0** | 76,982 | 37 | 9.27 |
| `xlsx_5k_multisheet` | 5,000 x 10 | 119.9 | 89.6 | 6.2 | 2.5 | 6.4 | **105.0** | 47,611 | 33 | 2.19 |
| `json_5k_nested` | 5,000 x 8 | 947.2 | 7.4 | 12.7 | 2.7 | 9.9 | **33.0** | 151,506 | 22 | 7.61 |
| `jsonl_10k_stream` | 10,000 x 5 | 877.2 | 11.6 | 8.6 | 4.7 | 12.3 | **37.3** | 268,204 | 16 | 10.20 |

---

## 4. Edge-Case Hardening Matrix

| Edge Case | Previous Behavior | Hardened Behavior |
| :--- | :--- | :--- |
| **Gzipped exports (`.csv.gz`, `.tsv.gz`, `.json.gz`, `.jsonl.gz`)** | Rejected as unsupported extension. | Transparently decompressed with `128 MiB` gzip-bomb guard (`MAX_DECOMPRESSED_BYTES`) and `"compression": "gzip"` metadata. |
| **UTF-16LE/BE Excel "Unicode Text" BOM** | Falsely rejected as containing raw NUL bytes. | Decoded cleanly as `utf-16` with post-decode `\x00` validation and `detected_encoding="utf-16"`. |
| **Windows-1252 (`cp1252`) instrument exports (`µg/mL`, `°C`)** | Raised UTF-8 `IngestionError`. | Falls back safely to `cp1252` (rejecting binary control bytes), normalizes `µg/mL` / `°C` units, and records `detected_encoding="cp1252"`. |
| **Semicolon CSV with quoted commas in headers** | Misdetected `,` due to naive `"," in first_line`. | Quote-aware 25-line consistency sniffer selects `;` reliably without scanning full file lines. |
| **Excel trailing empty comma ghost columns (`a,b,,,`)** | Generated bogus all-NULL `col_3..col_N` columns. | Trims trailing columns where header and all data cells are empty while preserving interior unnamed columns and rejecting ragged rows. |
| **Leading `#` instrument preamble comments** | Crashed with column-count mismatch on row 2. | Extracts leading `#` comment lines into `sidecar_metadata["preamble_comments"]`. |
| **>64-bit integer barcodes (`99999999999999999999`)** | Crashed `sqlite3.executemany` with `OverflowError`. | Preserved losslessly as `TEXT` (`identifier` when compact/unique) with explicit `coercion_warnings`. |
| **Excel `.xlsm` workbooks & `datetime.time` cells** | `.xlsm` rejected; `dt.time` fell back to `text`. | `.xlsm` supported via streaming `openpyxl`; `dt.time` classifies as `temporal`. |
| **Mid-registration cataloging exception** | Left orphaned `raw__*` table in SQLite. | Atomic cleanup drops partial `raw__*` tables and deletes uncommitted `_lb_datasets` entries. |

---

## 5. GUI Loading Latency (`/api/targets/<id>/visibility`, `/api/workspace`, upload)

**Branch:** `feat/loading-perf-and-visibility-api` · **Implementation:** `src/labboard_fabric/visibility_engine.py`, `src/labboard_fabric/visibility_api.py` · **Guard test:** `tests/test_loading_perf_and_diagnostics_api.py` (`< 120 ms` best-of-5 on `10,000 × 25`).

Measured in-process through `LabBoardMiddleware.dispatch` (no socket), median of 7 runs, Apple Silicon, Python 3.13, `csv_10k_mixed` workload (`10,000 × 25`: 20 numeric measures, each with its own NULL pattern, plus one `<LOD` TEXT column).

| Metric | Before (`query_rows(limit=None)` + Python loops) | After (one tuple scan + NumPy) | Change |
| :--- | ---: | ---: | ---: |
| **`GET /visibility` (default preview, 500 rows)** | `1,569 ms` | **`66 ms`** | **≈ 23× faster** |
| `GET /visibility?limit=1500` | `1,569 ms` | `73 ms` | ≈ 21× faster |
| `GET /visibility`, `10,000 × 25` with no NULLs | — | `49 ms` | — |
| `GET /workspace` snapshot (4 datasets, unchanged catalog) | `23.6 ms` | **`1.2 ms`** | ≈ 20× faster (cached suggestions) |
| Sequential 4-file upload batch (`5,000 × 14` each), total | `344 ms` | `321 ms` with `include_suggestions=false` on files 1–3 | `23 ms` saved per batch; grows with dataset count |

All numeric pair statistics match the previous implementation (`n_paired`, `r`, `rho`, `slope`, `intercept` for all `24` returned pairs agree within rounding) and an independent pure-Python oracle in the test suite.

### Root Causes Eliminated

1. **Whole-table boxing (`server.py`):** `query_rows(limit=None)` built `10,000` `dict` objects (`250,000` boxed cells) per request and every analysis re-read them. The endpoint now fetches only the preview page (`LIMIT/OFFSET`, default `500`, cap `1,500`) and runs **one** `SELECT <needed quoted cols> FROM <relation>` with `cursor.row_factory = None` into column-major `float64` arrays plus a finite mask.
2. **Per-pair Python loops (`M(M-1)/2` pairs × `N` rows):** Pearson, OLS, and `n_paired` now come from five BLAS matrix products over mean/σ-standardized columns. Pairwise-complete NULL handling is preserved exactly (`mask.T @ mask` counts, masked sums).
3. **`M(M-1)` Python sorts for Spearman:** columns are argsorted once. Pairs whose columns share a NULL pattern reuse the column ranks through one matrix product. Other pairs recompute tie-aware average ranks inside the pair's complete rows with one `cumsum` over the shared sort order, so `rho` stays **exact** under pairwise deletion (no global-rank approximation).
4. **Grouped statistics:** `eta_squared` for every `dimension × measure` pair uses `np.bincount` over integer group codes. Box stats (`n`, `min`, `q25`, `median`, `q75`, `max`, `mean`, `sd`, `n_zero`) run only for the top `24` pairs by a stable radix sort of codes over the already-sorted measure column.
5. **Repeated suggestion recomputation (`LabBoardMiddleware`):** `(alignment, link)` suggestions are cached by `(((dataset_id, sha256), …), (view descriptor JSON, …))`. `POST /api/datasets/upload` accepts `include_suggestions=false` (multipart field or query parameter) so intermediate files of a multi-file batch skip suggestion work.

### Remaining Cost Profile (`10,000 × 25`, distinct NULL pattern per column)

| Stage | Approx. share |
| :--- | ---: |
| SQLite tuple scan + column transpose | `13 ms` |
| Exact pairwise-deletion Spearman (`190` pairs, `380` subset rankings) | `24 ms` |
| Shared argsort, histograms, grouped/temporal box stats | `14 ms` |
| JSON encoding of the response (`≈ 0.6 MB`) | `5 ms` |
| Preview rows, descriptor, assembly | `10 ms` |

When all measures share one NULL pattern (or none), Spearman collapses to one matrix product and the endpoint stays near the scan + JSON floor (`49 ms` in the NULL-free case).
