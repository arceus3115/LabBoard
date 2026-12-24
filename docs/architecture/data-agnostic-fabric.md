# Architecture: LabBoard Data-Agnostic Ingestion & Organization Fabric

**Status:** Implemented Core Architecture (`labboard_fabric`)  
**Scope:** Local-first three-layer ingestion, Schema-on-Read SQLite catalog, statistical profiling, non-destructive vertical/horizontal organization views, dashboard-readiness contracts, and future browser/analytics evolution.  
**Related Docs:** [Heterogeneous Data Fabric Research](../research/heterogeneous-data-fabric.md) · [AGENTS.md](../../AGENTS.md) · [README.md](../../README.md) · [IMPLEMENTATION_PLAN.md](../../IMPLEMENTATION_PLAN.md)

---

## 1. Executive Summary & Architectural Invariants

Scientific studies span heterogeneous instruments, software formats, and human-authored clinical or experimental logs (`CSV`, `TSV`, `XLSX`, `JSON`/`JSONL`, and BIDS-style JSON sidecars).
Different machines emit different attributes, naming conventions, units, and entity keys.

`labboard_fabric` solves this with a **local-first, three-layer Data-Agnostic Fabric** built on Python 3.12+, stdlib `sqlite3`, `numpy`, `pydantic` v2, and `openpyxl`.
It decouples raw multi-format capture from Schema-on-Read profiling and explicit, researcher-approved organization views.

### Non-Negotiable Invariants

| Invariant | Engineering Guarantee |
| :--- | :--- |
| **Strict Scientific Boundary** | LabBoard never silently merges attributes, converts units, drops machine-exclusive columns, or invents domain equivalence. |
| **Immutable Raw Provenance** | Every ingested dataset lands in an immutable `raw__<dataset_id>` table carrying SHA-256 content hashes, `_lb_dataset_id`, and 1-based `_lb_source_row`. |
| **Cell Semantic Fidelity** | Leading-zero IDs (`"0042"`) remain `TEXT`/`identifier`, numeric `0` stays distinct from `NULL`, and mixed tokens (`"<LOD"`) stay `TEXT` with `coercion_warnings`. |
| **Frozen Immutable Contracts** | All domain models inherit Pydantic v2 `ConfigDict(frozen=True, extra="forbid")` to prevent silent schema drift or accidental mutation. |
| **SQLite Identifier Safety** | Every SQLite table and column identifier is escaped via `quote_ident(...)` (`"` doubled as `""`), safely supporting spaces, brackets, slashes, and `%`. |
| **Non-Destructive Organization** | Vertical alignments (`UNION ALL`) and horizontal entity links (`LEFT`/`INNER JOIN`) materialize as SQL views over immutable raw tables with unit and `M:N` fan-out guards. |
| **Local-First Zero Egress** | All parsing, storage, profiling, and view queries execute strictly locally with zero outbound network traffic. |

---

## 2. Three-Layer Fabric Architecture

```mermaid
flowchart TB
    subgraph L1["Layer 1: Immutable Raw Ingestion & Provenance (ingest.py)"]
        Files["Heterogeneous Lab Files\n(CSV / TSV / XLSX / JSON + BIDS Sidecar)"]
        Parse["Raw Token Parser & Sidecar Loader\n(UTF-8, openpyxl, JSON/JSONL, 1-level flatten)"]
        Guards["Data Integrity Guards\n(Leading-zero IDs, 0 vs NULL, mixed tokens, unit hints)"]
        RawTbl["Immutable SQLite Tables\n(raw__{dataset_id} + SHA-256 + _lb_source_row)"]
    end

    subgraph L2["Layer 2: Schema-on-Read Catalog & Profiler (catalog.py)"]
        Meta["SQLite Metadata Registry\n(_lb_datasets, _lb_views)"]
        Prof["SQLite + NumPy Profiler\n(Quantiles, stddev, nulls, zeros, top values)"]
        Roles["Role & Key Classifier\n(identifier, dimension, measure, temporal, metadata)"]
    end

    subgraph L3["Layer 3: Non-Destructive Organization Views (FabricWorkspace)"]
        Suggest["Advisory Suggestion Engine\n(Alignment & Entity Link Candidates)"]
        Align["Vertical Attribute Alignment\n(AlignmentSpec -> UNION ALL + Unit Gate + Coverage)"]
        Link["Horizontal Entity Linking\n(EntityLinkSpec -> LEFT/INNER JOIN + M:N Guard)"]
        Desc["Uniform OrganizedViewDescriptor\n(Dashboard-Readiness Contract)"]
    end

    Files --> Parse --> Guards --> RawTbl
    RawTbl --> Prof --> Roles --> Meta
    Meta --> Suggest
    Meta --> Align
    Meta --> Link
    Suggest -. "Researcher approves spec" .-> Align
    Suggest -. "Researcher approves spec" .-> Link
    Align --> Desc
    Link --> Desc
```

### Package Module Map (`src/labboard_fabric/`)

| Module | Layer | Responsibilities |
| :--- | :--- | :--- |
| `exceptions.py` | Shared | Typed error hierarchy (`FabricError`, `IngestionError`, `CatalogNotFoundError`, `SchemaAlignmentError`, `UnitConflictError`, `LinkIntegrityError`). |
| `models.py` | Shared | Frozen Pydantic v2 models for profiles, datasets, alignment/link specs, suggestions, diagnostics, and `OrganizedViewDescriptor`. |
| `ingest.py` | Layer 1 | Format-specific ingestion (`CSV`, `TSV`, `XLSX`, `JSON`/`JSONL`), BIDS sidecar loading, header unit hint extraction, and cell-safety rules. |
| `catalog.py` | Layer 2 | `FabricCatalog` SQLite lifecycle, `quote_ident`, immutable `raw__*` materialization, NumPy profiling, `DashboardRole` assignment, and view registration. |
| `organize.py` | Layer 3 | Advisory suggestions (`suggest_attribute_alignments`, `suggest_entity_links`), alignment/link planners (`plan_alignment` with `schema_matrix`, `plan_entity_link`), `compute_entity_overlap_upset`, non-destructive SQL views (`create_aligned_view`, `preview_entity_link`, `create_linked_view`), and `describe_for_dashboard`. |
| `workspace.py` | Layer 3 | Ergonomic `FabricWorkspace` facade (`add_dataset`, `create_aligned_view`, `create_linked_view`, `compute_entity_overlap_upset`, `describe_for_dashboard`, `query_rows`). |
| `stats_models.py` | Analytics | Zero-dependency pure-NumPy / stdlib `math` statistical modeling core: special functions (`t`, `F`, `chi2`, `norm`), bivariate regressions (`OLS` + CI/PI, `Theil–Sen`, centered QR polynomials, log/power/exp, `LOWESS`, Levenberg–Marquardt `4PL` dose-response, AIC selection, Breusch–Pagan residuals), group inference (`Welch t`, `Mann–Whitney U`, `One-way`/`Welch ANOVA`, `Kruskal–Wallis H`, Holm–Bonferroni post-hoc, Silverman KDE violins), exact `Kaplan–Meier` / ECDF with Greenwood `95% CI`, univariate moments, and standardized 2D SVD PCA biplots. |
| `visibility_engine.py` | Visibility | Vectorized NumPy analytics core with two-pass subset-centered cancellation guards (pairwise Pearson `r`, tie-adjusted Spearman `ρ`, OLS slopes, grouped `η²`, histograms) used by local visibility endpoints. |
| `visibility_api.py` | Visibility | Target visibility and on-demand `/model` payload builders combining vectorized associations, `stats_models.py` fits, `alignment_diagnostics` (per-source trends, ANCOVA partial `r`, Simpson's paradox, scale-shift checks, `schema_matrix`), and `linkage_diagnostics` (cross-link tagging, `1:N` pseudoreplication warnings, fan-out-collapsed attrition checks). |
| `server.py` | Visibility | Zero-dependency stdlib `ThreadingHTTPServer` (`127.0.0.1`), multipart upload handler, `/api/targets/<id>/model`, SQLite cancel endpoint, cached workspace snapshots, and static GUI asset serving. |

---

## 3. Layer 1 — Immutable Raw Ingestion & Provenance

Layer 1 (`ingest_file`) parses heterogeneous local files without `pandas`-style silent type coercion and produces structured `ParsedDataset` objects ready for immutable SQLite storage.

### 3.1 Supported Formats & Semi-Structured Normalization

| Format | Handling Details |
| :--- | :--- |
| **`CSV` / `TSV`** | Decodes UTF-8, UTF-8-SIG, UTF-16 BOM, and Windows-1252 (`cp1252`) fallback; quote-aware delimiter detection; captures leading `#` preamble comments into `sidecar_metadata["preamble_comments"]`; trims trailing empty ghost columns while reading raw string tokens directly without implicit numeric casting. |
| **`XLSX` / `XLSM`** | Streams via `openpyxl` (`read_only=True, data_only=True`) over in-memory bytes. Supports loading a named worksheet (`sheet_name`) or all non-empty worksheets (`all_sheets=True`). Preserves `date`/`datetime`/`time` temporals and skips empty trailing rows and columns. |
| **`JSON` / `JSONL`** | Accepts arrays of objects (`[{...}]`), line-delimited JSON (`.jsonl`/`.ndjson`), and wrapper objects (`{"data": [...]}` or `{"records": [...]}`). Flattens single-level nested scalar dictionaries (`{"acq": {"tr": 2000}}` $\rightarrow$ `acq.tr`) while serializing deeper nested lists or objects losslessly as JSON strings (`logical_type="json_nested"`). |
| **Gzipped Streams (`.gz`)** | Transparently decompresses `.csv.gz`, `.tsv.gz`, `.tab.gz`, `.json.gz`, `.jsonl.gz`, and `.ndjson.gz` (plus `.gz` with `format_override`) under a `128 MiB` decompression guard (`MAX_DECOMPRESSED_BYTES`), recording `"compression": "gzip"` in metadata. |
| **In-Memory Bytes (`ingest_bytes`)** | `ingest_bytes(...)`, `FabricCatalog.register_bytes(...)`, and `FabricWorkspace.add_dataset_bytes(...)` ingest uploaded streams directly without temporary disk writes, returning optional `IngestionMetrics` telemetry. |
| **BIDS-Style Sidecars** | `sidecar_path` or `sidecar_data` attaches dataset-level scalar metadata (e.g., `Manufacturer`, `MagneticFieldStrength`) to `DatasetRecord.sidecar_metadata` and per-field metadata (`Units`, `Description`) to matching attributes. |

### 3.2 Provenance & Deterministic Error Handling

- **Content Fingerprinting:** Every source file is hashed with **SHA-256** (`DatasetRecord.sha256`) alongside `source_path`, `source_format`, optional `sheet_name`, and UTC `ingested_at`.
- **Row-Level Provenance Columns:** Every `raw__<dataset_id>` table automatically prepends two system columns:
  - `_lb_dataset_id TEXT NOT NULL` — identifies the owning dataset across downstream unions and joins.
  - `_lb_source_row INTEGER NOT NULL` — preserves the 1-based observation row index from the original source file.
- **Explicit Failure Boundaries:** Missing files, unsupported extensions, corrupt CSV/JSON/XLSX inputs, or headerless empty files raise `IngestionError` cleanly.

### 3.3 Data Integrity Rules (No Silent Mutations)

1. **Leading-Zero Identifier Preservation:** Any string column containing leading-zero digit strings matching `^0\d+$` (e.g., `"0042"`, `"0105"`) stays `sqlite_type="TEXT"` and `logical_type="identifier"`. It is never cast to integer `42`.
2. **`0` vs. `NULL` Separation:** Empty strings (`""`), `None`, and explicit null sentinels (`"NA"`, `"N/A"`, `"null"`, `"NULL"`, `"NaN"`) map to SQL `NULL` (`n_null`). Numeric zeros (`"0"`, `0`, `0.0`) remain numeric zero and increment `n_zero` and `n_non_null`.
3. **Mixed Numeric + Text Token Safety:** When a numeric column contains non-null text tokens (e.g., `[1.2, 3.4, "<LOD"]`), LabBoard never drops `"<LOD"` to `NULL`. It keeps the column as `sqlite_type="TEXT"` and appends an explicit explanation to `AttributeProfile.coercion_warnings`.
4. **64-Bit SQLite Integer Overflow Protection:** Integer tokens exceeding signed 64-bit bounds (`[-2^63, 2^63 - 1]`, such as 20-digit barcode IDs) stay lossless `TEXT` with an explicit `coercion_warnings` entry instead of crashing SQLite or losing precision in `REAL`.
5. **Unit Hint Extraction Without Conversion:**
   - Trailing parenthesized or bracketed header suffixes (`TR (ms)` $\rightarrow$ `raw_unit="ms"`, `hippocampus_vol [mm3]` $\rightarrow$ `raw_unit="mm3"`) populate `UnitHint(source="header")` while leaving `original_name` untouched.
   - BIDS sidecar `Units` entries populate `UnitHint(source="sidecar")`.
   - If both a header unit and a sidecar `Units` value exist and disagree, LabBoard preserves a deterministic unit hint and records a warning in `coercion_warnings`. Units are never silently converted.

---

## 4. Layer 2 — Schema-on-Read Attribute & Entity Catalog

Layer 2 (`FabricCatalog`) stores raw tables and metadata inside SQLite (`":memory:"` or a local `.sqlite`/`.db` path) and profiles every attribute using SQLite aggregates plus NumPy vectorized statistics.

### 4.1 SQLite Storage & Metadata Schema

- **Immutable Raw Tables:** `raw__<dataset_id>` stores all ingested rows using `quote_ident(...)` for safe handling of arbitrary column names (including spaces, brackets, slashes, quotes, and `%`).
- **Metadata Tables:**
  - `_lb_datasets`: persists serialized `DatasetRecord` JSON documents keyed by `dataset_id`.
  - `_lb_views`: persists view kind (`aligned_union` or `entity_link`), relation name, SQL definition, and serialized `OrganizedViewDescriptor` JSON keyed by `view_id`.

### 4.2 Statistical Profiling & `AttributeProfile`

For every column in a dataset or organized view, `FabricCatalog.profile_relation_columns(...)` computes a frozen `AttributeProfile`:

- **Identity & Semantics:** `attribute_id`, `dataset_id`, `original_name`, `column_name`, `sqlite_type` (`INTEGER` | `REAL` | `TEXT`), `logical_type` (`integer` | `float` | `boolean` | `temporal` | `identifier` | `categorical` | `text` | `json_nested`), `role` (`DashboardRole`), `unit_hint` (`UnitHint`), and optional `description`.
- **Completeness & Cardinality:** `n_total`, `n_non_null`, `n_null`, `n_zero`, `n_distinct`, `null_ratio`, `uniqueness_ratio`, and `is_candidate_key`.
- **NumPy Distribution Summary (`NumericSummary`):** For numeric columns (`INTEGER`/`REAL`), NumPy computes `min`, `p25`, `median`, `mean`, `p75`, `max`, and sample `stddev` (`ddof=1` for `n >= 2`, `0.0` for `n == 1`). For mixed numeric + censored `TEXT` assay columns (e.g., `<LOD`, `ND`) where at least 50% of non-null cells are finite numbers (and `>= 2` finite values exist), raw `TEXT` storage and `coercion_warnings` remain unchanged while `n_censored` and `censored_numeric_summary` summarize the finite numeric subset.
- **Broadened Axis & Grouping Hints:** `is_discrete_groupable` marks dimensions, booleans, and low-cardinality repeated integer columns (`2 <= n_distinct <= 15`, `n_non_null > n_distinct`) for grouped charts without losing their `measure` numeric summary; `is_temporal_axis` marks temporal columns, calendar `year` columns (`1800..2200`), and explicit elapsed time/step axes while excluding demographic `age` and scanner timing parameters (`TR`, `TE`).
- **High-Cardinality Categorical Dimensions:** Repeated compact non-prose string labels (`n_distinct < n_non_null`, `uniqueness_ratio <= 0.85`, compact length) classify as `categorical` (`dimension`) rather than dropping into `metadata` above 20 distinct values.
- **Categorical Frequencies (`ValueFrequency`):** Top values with exact counts and ratios (`top_values`).
- **Diagnostics:** `coercion_warnings` capturing mixed tokens or unit-source conflicts.

### 4.3 `DashboardRole` Classification & Candidate Keys

Each attribute receives a deterministic `DashboardRole` to guide downstream chart eligibility and grouping:

| `DashboardRole` | Typical `LogicalType` & Heuristics | Downstream Usage |
| :--- | :--- | :--- |
| **`identifier`** | High-uniqueness IDs, leading-zero strings (`"0042"`), `subject_id`/`sample_id`/`well` keys, candidate keys. | Entity linking keys, row provenance, point hover labels (never auto-plotted as continuous numeric predictors). |
| **`dimension`** | Low-to-moderate cardinality `categorical` or `boolean` attributes (e.g., `diagnosis`, `scanner`, `treatment`). | Grouping axes, color/facet channels, cohort filters. |
| **`measure`** | Continuous or discrete numeric attributes (`float`/`integer`) representing experimental observations. | Quantitative Y/X axes, distributions, statistical summaries. |
| **`temporal`** | ISO dates, timestamps, or elapsed time columns (`logical_type="temporal"`). | Longitudinal series, kinetic curves, timeline ordering. |
| **`metadata`** | Free text, nested JSON blobs (`json_nested`), constant/auxiliary annotations, or provenance fields. | Context panels, provenance inspection, audit trails. |

**Candidate Key Detection (`is_candidate_key`):** An attribute is flagged as a candidate key when it has non-empty values, zero nulls (`n_null == 0`), complete uniqueness (`uniqueness_ratio == 1.0`), and a key-compatible logical type (not floating-point measurements or nested JSON blobs).

---

## 5. Layer 3 — Non-Destructive Organization Views

Layer 3 lets researchers organize multiple heterogeneous datasets into unified, queryable SQL views without copying or mutating Layer 1 raw tables.

### 5.1 Advisory Candidate Suggestions (Human-in-the-Loop)

Before building views, the fabric can inspect the catalog and propose ranked candidates:

- **Vertical Alignment Suggestions (`suggest_attribute_alignments` -> `AlignmentCandidateSuggestion`) & Transitive Planner (`plan_alignment` / `auto_align_datasets`):** Compares attributes across 2..N datasets by normalized name similarity, logical type compatibility, and unit compatibility. `plan_alignment` transitively clusters compatible concepts (`<= 1` column per dataset per concept), separates `unit_conflicts` explicitly, returns a per-concept × per-dataset `schema_matrix` (presence, coverage ratio, SQLite type, unit, `<LOD` count, conflict/promotion/exclusive flags without converting units), and allocates a non-colliding `view_id`.
- **Horizontal Entity Link Suggestions (`suggest_entity_links` -> `LinkCandidateSuggestion`) & Auto-Preconditioned Planner (`plan_entity_link` / `create_auto_linked_view`):** Compares identifier and foreign-key columns across datasets or views using exact, normalized (`trim`/`lower`), and safe canonical-ID-core overlap (e.g., `"SUB-0042"` ↔ `"0042"` in pure SQLite without mutating raw values), automatically upgrades `1:N`/`M:N` single keys to 2-column composite keys when that resolves fan-out, and allocates a non-colliding `view_id`.
- **Cross-Dataset Entity Overlap UpSet (`compute_entity_overlap_upset`):** Partitions the union of primary entity keys across cataloged datasets into mutually exclusive cohort intersections using the strongest collision-free `match_mode` (`canonical` → `normalized` → `exact`), reporting exact `distinct_entities`, `total_union_entities`, and `sample_entities` without silently merging colliding IDs.

Suggestions are strictly read-only recommendations. No alignment or join activates until the researcher supplies an explicit spec.

### 5.2 Vertical Attribute Alignment (`AlignmentSpec`)

Vertical alignment (`create_aligned_view`) stacks records from multiple machines or batches (e.g., Siemens 3T CSV + GE 3T JSON) into a single SQLite `VIEW` (`view__<view_id>`) using `UNION ALL`:

```python
AlignmentSpec(
    view_id="all_mri_scans",
    title="Combined 3T MRI Scans (Siemens + GE)",
    dataset_ids=("siemens_mri", "ge_mri"),
    aligned_attributes=(
        AttributeAlignmentItem(
            concept_name="subject_id",
            sources={"siemens_mri": "subject_id", "ge_mri": "subject_code"},
        ),
        AttributeAlignmentItem(
            concept_name="hippocampal_volume",
            sources={"siemens_mri": "hippocampus_vol [mm3]", "ge_mri": "hippocampal_volume"},
        ),
    ),
    include_unmapped_attributes=True,
)
```

**Built-in Safeguards:**

1. **Unit-Conflict Gating:** Before creating the view, the organizer compares normalized unit hints across all source columns in each `AttributeAlignmentItem`. Any incompatible unit pair (e.g., `TR (ms)` vs. `acq.tr` in `s`) raises `UnitConflictError` unless the researcher explicitly sets `allow_unit_mismatch=True` (which preserves raw values without conversion and records a visible warning on the view descriptor).
2. **Machine-Exclusive Attribute Preservation:** With `include_unmapped_attributes=True` (the default), columns exclusive to Siemens or GE remain in the aligned view (projected as `NULL` for rows from datasets lacking that column, and disambiguated as `<dataset_name>__<column_name>` on name collisions) rather than being dropped.
3. **Provenance Preservation:** Every stacked row retains `_lb_dataset_id`, `_lb_dataset_name`, and `_lb_source_row`, making source-machine stratification trivial in dashboards.
4. **Attribute Coverage Matrix (`attribute_coverage`):** Computes exact per-attribute, per-dataset non-null coverage ratios (`dict[column_name, dict[dataset_id, float]]`) so dashboards display which machines supply which fields.

### 5.3 Horizontal Entity Linking (`EntityLinkSpec`)

Horizontal linking (`preview_entity_link` / `create_linked_view`) attaches attributes from a right relation (e.g., clinical cohort XLSX) onto a left dataset or aligned view (e.g., `all_mri_scans`) via a non-destructive SQL `VIEW` (`view__<view_id>`):

```python
EntityLinkSpec(
    view_id="mri_with_clinical",
    title="3T MRI Scans + Clinical Demographics",
    left_id="all_mri_scans",
    right_id="clinical_demographics",
    left_keys=("subject_id",),
    right_keys=("participant_id",),
    join_type="left",
    normalize_keys=True,
    right_prefix="clinical_",
    allow_many_to_many=False,
)
```

**Built-in Safeguards:**

1. **Non-Dropping Default (`join_type="left"`):** Unmatched observations from the left relation remain visible by default instead of disappearing silently.
2. **Explicit Key Normalization (`normalize_keys`):** Normalization (`LOWER(TRIM(CAST(... AS TEXT)))`) is opt-in and explicitly recorded in the spec without mutating raw key values.
3. **Full `LinkDiagnostics` & `M:N` Fan-Out Guard:** Every link computes exact pre-materialization diagnostics:
   - `cardinality`: `"1:1"`, `"N:1"`, `"1:N"`, `"M:N"`, or `"empty"`.
   - Row and key accounting: `left_rows`, `right_rows`, `result_rows`, `left_matched_rows`, `left_unmatched_rows`, `left_null_key_rows`, `left_non_null_unmatched_rows`, `right_null_key_rows`, `left_coverage_ratio`, `right_distinct_keys`, `right_matched_keys`, `right_unmatched_keys`, and `row_multiplier`.
   - Match-tier and fan-out distributions: `key_match_breakdown` (`exact`, `normalized`, `canonical` counts summing to `left_matched_rows`) and `multiplicity_buckets` (`0`, `1`, `2`, `3_5`, `6_plus` right matches per left row).
   - Sample unmatched keys (`sample_unmatched_left_keys`, `sample_unmatched_right_keys`) for rapid troubleshooting.
   - `fan_out_detected`: `True` whenever `result_rows > left_rows` (`1:N` or `M:N`).
   - **Hard `M:N` Block:** If `cardinality == "M:N"` and `allow_many_to_many=False`, LabBoard refuses to materialize the view and raises `LinkIntegrityError(message, diagnostics=...)`, preventing accidental row multiplication that would distort downstream sample sizes (`N`) and statistics.
   - **Downstream Visibility Diagnostics (`visibility_api.py`):** Aligned views expose `alignment_diagnostics` (per-source `source_trends`, `simpson_paradox` reversal/confounding flags, and `>= 10×` cross-source scale-shift warnings without unit conversion). Linked views expose `linkage_diagnostics` (origin-side `is_cross_link` association tags and `attrition_checks` comparing matched vs. unmatched left-row distributions after collapsing `1:N` fan-out).

### 5.4 Uniform Dashboard-Readiness Contract (`OrganizedViewDescriptor`)

Downstream dashboard components should not care whether a user is visualizing a single raw dataset, a vertically aligned multi-machine view, or a horizontally linked cohort view.
`FabricWorkspace.describe_for_dashboard(target_id)` (and `describe_for_dashboard(catalog, target_id)`) exposes every target through one uniform, frozen contract: **`OrganizedViewDescriptor`**, paired with `FabricWorkspace.query_rows(target_id, limit=..., offset=...)` for row reads.

```mermaid
flowchart LR
    RawDS["Single Raw Dataset\n(kind='dataset')"] --> Desc
    AlignedV["Aligned Multi-Machine View\n(kind='aligned_union')"] --> Desc
    LinkedV["Linked Study View\n(kind='entity_link')"] --> Desc

    Desc["OrganizedViewDescriptor\n- identifiers / dimensions / measures / temporals / metadata\n- row_count & source_dataset_ids\n- attribute_coverage matrix\n- link_diagnostics & warnings"] --> Dash["Downstream Dashboards\n(Home Views, Group Tabs, Stage 1-4+ Analytics)"]
```

Every `OrganizedViewDescriptor` partitions profiled columns by `DashboardRole` (`identifiers`, `dimensions`, `measures`, `temporals`, `metadata_attributes`), carries `attribute_coverage`, attaches `link_diagnostics` when applicable, and surfaces all inherited `warnings` so UI views can render transparent badges without querying raw internals.

---

## 6. Exception Hierarchy & Failure Isolation

All domain errors descend from `FabricError` so callers and UI orchestrators can handle failures deterministically without corrupting catalog state:

```mermaid
flowchart TD
    FE["FabricError"] --> IE["IngestionError\n(missing/corrupt/empty file)"]
    FE --> CNFE["CatalogNotFoundError\n(unknown dataset, view, or attribute)"]
    FE --> SAE["SchemaAlignmentError\n(invalid alignment spec)"]
    SAE --> UCE["UnitConflictError\n(incompatible units across datasets)"]
    FE --> LIE["LinkIntegrityError\n(blocked M:N fan-out; carries .diagnostics)"]
```

- A failed ingestion never creates a partial `raw__*` table or `_lb_datasets` entry.
- A rejected alignment (`UnitConflictError`) or blocked link (`LinkIntegrityError`) leaves existing datasets and views intact and returns actionable diagnostics.

---

## 7. Future Evolution: Browser Execution & Multi-Stage Analytics

The current `labboard_fabric` core establishes the verified, local-first relational foundation in Python + SQLite.
The architecture preserves clean extension seams for the roadmap in [IMPLEMENTATION_PLAN.md](../../IMPLEMENTATION_PLAN.md):

### 7.1 Pyodide + DuckDB-Wasm Browser Topology

1. **Direct Pyodide Execution:** Because `labboard_fabric` relies only on `sqlite3`, `numpy`, `pydantic`, and `openpyxl`, the core package can execute directly inside a browser **Pyodide** Web Worker with zero data egress.
2. **DuckDB / DuckDB-Wasm Storage Adapter:** `FabricCatalog` isolates SQL DDL, relation queries, and profiling behind explicit methods (`register_file`, `register_view`, `fetch_rows`, `profile_relation_columns`). Adding a DuckDB or DuckDB-Wasm backend enables columnar streaming on larger multi-megabyte exports and zero-copy **Apache Arrow IPC** handoff to Pyodide while keeping `models.py` and `OrganizedViewDescriptor` unchanged.
3. **Strict Local Privacy:** Browser builds enforce offline-capable Service Worker caching and strict CSP (`connect-src 'self'` / `'none'`), validated by automated network-blocked E2E tests.

### 7.2 Expanded Ingestion (Native Instruments & Collapsed Plate Matrices)

- **Tier 1 Native Parsers (`allotropy` / ASM):** Deterministic instrument fingerprinting will project Allotrope Simple Model outputs into Layer 1 raw tables with exact QUDT/ASM units and preamble metadata.
- **Collapsed Spreadsheet Un-Collapsing:** Reversible un-collapsing operators (96/384-well plate matrix unpivoting, merged header expansion, multi-block sheet partitioning) will emit Layer 1 provenance-preserving tables (`_lb_source_row`, plate coordinates, value flags) that plug straight into Layer 2 cataloging and Layer 3 linking.

### 7.3 Stages 1–4+ Analytics, Dashboards & Reproducible Recipes

`OrganizedViewDescriptor` feeds directly into the planned multi-stage visualization and statistical pipeline:

- **Stage 1 — Direct Observation Views:** Grouped bar + points, strip/box/violin plots, plate heatmaps, scatter, and time-series views derived from `dimensions`, `measures`, `temporals`, and `identifiers`.
- **Stage 2 — Summaries & Comparisons:** Mean/median/SD/SEM/95% CI with explicit `N`, assumption-checked t-test/ANOVA, and OLS linear regression.
- **Stage 3 — Parametric & Signal Models:** 4PL/5PL dose-response curves, Kaplan–Meier survival curves, and opt-in Savitzky–Golay kinetic derivatives.
- **Stage 4+ — Extensible Plugins & Recipes:** Versioned data-free **JSON Board Recipes** (capturing `AlignmentSpec`, `EntityLinkSpec`, transforms, analyses, and Home + Group Tab layouts) plus one-click standalone **Python script** and publication figure (`SVG`, `300-DPI PNG`, `PDF`) export.
