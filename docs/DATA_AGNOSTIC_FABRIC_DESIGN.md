# System Design: LabBoard Data-Agnostic Fabric Processing

**Status:** Proposed (Pre-M0 Architecture Baseline)  
**Scope:** End-to-end local-first ingestion, canonical normalization, multi-stage analytical processing, view composition, recipe replay, and reproducible export across arbitrary scientific lab datasets.  
**Related Docs:** [IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md) · [pre-plan.txt](../pre-plan.txt) · [ideas.txt](../ideas.txt) · [README.md](../README.md)

---

## 1. Executive Summary & Design Goals

### 1.1 The Problem

Scientific laboratories generate heterogeneous, non-uniform data files: 96/384-well plate matrices, multi-sheet Excel workbooks with preamble instrument metadata, CSV/TSV dumps with units embedded in headers, and vendor-specific instrument outputs (ELISA, qPCR, HPLC, cell counters).

Traditional approaches fail in one of two ways:
1. **Brittle point-to-point parsers:** Building custom chart scripts for each instrument creates an $N \times M$ maintenance explosion ($N$ formats $\times$ $M$ analyses/charts).
2. **Naive "auto-CSV" BI dashboards:** Generic tabular uploaders silently coerce types, strip units, confuse replicate IDs (`1, 2, 3`) with continuous predictors, blur `0` vs. blank vs. invalid cells, and break when the next batch reorders columns.

### 1.2 The Data-Agnostic Fabric Solution

LabBoard introduces a **Data-Agnostic Fabric**: an in-browser, strongly-typed intermediate processing layer that decouples **how data arrives** (Tier 1–3 ingestion) from **how data is analyzed** (Stage 1–4+ operators), **visualized** (Home + Group Tabs), and **reproduced** (JSON Recipes + Python script export). This collapses complexity from $O(N \times M \times K)$ to $O(N + M + K)$.

### 1.3 Non-Negotiable Architectural Invariants

| Invariant | Engineering Guarantee |
| :--- | :--- |
| **Zero Data Egress** | Filenames, headers, raw cells, schema profiles, and computed results never leave the browser. All computation executes in local Web Workers (DuckDB-Wasm + Pyodide). |
| **Zero Silent Mutations** | Units are never converted or relabeled silently; ambiguous headers, sheets, or variable roles always halt for explicit user confirmation. |
| **Lossless Cell Provenance** | Every normalized observation retains exact source coordinates (`sheet`, `row`, `col`, `plate_pos`) and value-state classification (`VALID`, `ZERO`, `EMPTY`, `BELOW_LOD`, `OVERFLOW`, `PARSE_ERROR`). |
| **Monotonic State Safety** | Each file load or recipe replay carries a monotonic `datasetEpoch` token. Late async worker messages from superseded loads can never overwrite active state. |
| **Browser ↔ Python Parity** | In-browser Pyodide execution and exported standalone Python scripts compile from the exact same declarative IR (`TransformStep[]` + `AnalysisSpec[]` + `ChartSpec[]`). |
| **Failure Isolation** | A failed Stage 2/3 statistical model never breaks Stage 1 raw visualizations; stale annotations are purged and replaced with structured diagnostics. |

### 1.4 Explicit Non-Goals (Pilot / v1)

- No server-side compute, cloud file storage, or multi-tenant LIMS database.
- No silent unit conversion (e.g., `mV` $\rightarrow$ `V` or `µM` $\rightarrow$ `nM`) without an explicit, saved user transform step.
- No automatic statistical imputation of missing values.
- No black-box LLM inference on raw experimental values in the critical path.

---

## 2. High-Level System Architecture & Runtime Topology

LabBoard runs as a client-side React/TypeScript web application backed by two specialized Web Workers exchanging columnar data via **Apache Arrow IPC** binary buffers.

```mermaid
flowchart TB
    subgraph MainThread["Main Thread (React + TypeScript UI)"]
        Drop["Drop Zone & File Reader\n(File / ArrayBuffer)"]
        Coord["Fabric Orchestrator\n(Epoch Manager & State Machine)"]
        Confirm["Mapping & Unit Confirmation UI\n(<= 2-click review)"]
        Compose["Dashboard Composer\n(Home + Named Group Tabs)"]
        Render["Plotly Renderer + Figure Exporter\n(SVG / 300-DPI PNG / PDF)"]
        RecipeStore["Local Recipe Store\n(IndexedDB — JSON Recipes Only)"]
    end

    subgraph DuckWorker["Worker A: DuckDB-Wasm"]
        Sniff["Fast CSV/TSV Sniffer\n& Streaming Profiler"]
        SQL["Columnar Profiling\n(Count, Nulls, Distinct, Quantiles)"]
        Agg["Stage 1/2 Fast Aggregations"]
    end

    subgraph PyWorker["Worker B: Pyodide (NumPy / SciPy / Pandas / Allotropy)"]
        ASM["Tier 1: Allotropy ASM Parser"]
        XLSX["Tier 2: XLSX / Matrix Normalizer"]
        Stats["Stage 2/3/4+ Statistical & Curve Engine\n(t-test, ANOVA, OLS, 4PL/5PL, KM, Deriv)"]
        CodeGen["Deterministic Python Script Generator"]
    end

    Drop --> Coord
    Coord -- "ArrayBuffer (Transferable)" --> DuckWorker
    Coord -- "ArrayBuffer (Transferable)" --> PyWorker
    DuckWorker <-- "Apache Arrow IPC Stream\n(Pinned Arrow Major Version)" --> PyWorker
    DuckWorker --> Coord
    PyWorker --> Coord
    Coord --> Confirm
    Confirm --> Compose
    Compose --> Render
    Coord <--> RecipeStore
```

### 2.1 Dual-Worker Division of Responsibility

| Concern | Owner | Rationale |
| :--- | :--- | :--- |
| Fast CSV/TSV preview, delimiter sniffing, basic column profiling (`N`, nulls, distincts, min/max, quantiles) | **DuckDB-Wasm Worker** | Fast startup (~200–400 ms cached), low memory overhead, lets the mapping preview render immediately while Pyodide warms up. |
| Native vendor parsing (`allotropy`), complex multi-sheet/matrix `XLSX` parsing (`openpyxl`/`pandas`) | **Pyodide Worker** | Rich scientific Python ecosystem; exact parity with desktop Python exports. |
| Stage 2/3/4+ statistics (`scipy.stats`, `scipy.optimize.curve_fit`, assumption checks, numerical derivatives) | **Pyodide Worker** | Battle-tested reference implementations matching peer-reviewed Python workflows. |
| Recipe serialization, tab layout, interactive Plotly rendering, SVG/PNG/PDF export | **Main Thread** | Direct DOM/Canvas access; keeps UI responsive by never blocking the main thread with parsing or nonlinear optimization. |

### 2.2 Arrow IPC Runtime Handoff Contract

To eliminate expensive JSON serialization and floating-point drift between DuckDB-Wasm, Pyodide, and the Main Thread:

1. **Pinned Arrow ABI:** DuckDB-Wasm (`apache-arrow` JS) and Pyodide (`pyarrow` / Arrow C-stream bridge) must pin a matching Arrow IPC major format version (validated in M0).
2. **Transferable Buffers:** Serialized Arrow IPC `Uint8Array` buffers are transferred across `postMessage` using `Transferable` ownership transfer (zero-copy between workers and main thread).
3. **Boundary Verification Check:** Every DuckDB $\leftrightarrow$ Pyodide handoff validates row count, column count, null count, and distinct count invariants in debug/test runs (M0 acceptance gate).

### 2.3 Epoch-Based Concurrency & Stale Result Prevention

Every file drop or recipe replay increments a monotonic `datasetEpoch: number` managed by the `FabricOrchestrator`:
- Every worker RPC request embeds `{ epoch, requestId }`.
- Starting a new load triggers cancellation of in-flight jobs for `epoch - 1` (via `AbortController` / cooperative worker check).
- Any worker response arriving with `response.epoch !== currentEpoch` is **dropped unconditionally** before touching UI state or charts.

---

## 3. Canonical Data Model (The Fabric IR)

Regardless of whether the input is a messy BioTek 96-well Excel dump, an Allotrope qPCR file, or a flat CSV, the ingestion layer emits a **Normalized Dataset Bundle** consisting of three immutable structures:

```typescript
interface NormalizedDatasetBundle {
  epoch: number;
  envelope: DatasetEnvelope;
  schemaGraph: SchemaGraph;
  catArrowIpc: Uint8Array; // Canonical Assay Table (Apache Arrow IPC)
}
```

### 3.1 Dataset Envelope (Provenance & Stripped Metadata)

```typescript
interface DatasetEnvelope {
  fileHashSha256: string;          // Local content fingerprint (never transmitted)
  fileName: string;                // Display-only local label
  fileFormat: "csv" | "tsv" | "xlsx" | "asm_native";
  ingestionTier: "tier1_native" | "tier2_tabular" | "tier3_replay";
  layoutGeometry: "tidy_table" | "wide_replicates" | "plate_96" | "plate_384" | "multi_block";
  vendorParserId?: string;         // e.g., "molecular_devices_softmax_pro"
  extractedMetadata: Record<string, string>; // Stripped preamble key/value pairs (instrument, date, temp)
  warnings: FabricDiagnostic[];
}
```

### 3.2 Canonical Assay Table (`CAT`)

The `CAT` is a tidy, strongly-typed columnar Arrow table. In addition to user data columns, it carries **reserved provenance & cell-quality columns** (prefixed with `_lb_`):

| Column | Arrow Type | Purpose |
| :--- | :--- | :--- |
| `<field_id>` (1..N) | `Float64`, `Utf8`, `Timestamp`, `Bool`, `Dictionary` | Normalized, typed experimental measurements and grouping variables. |
| `_lb_row_id` | `Int32` | Stable 0-based observation index in the normalized table. |
| `_lb_src_sheet` | `Dictionary<Int16, Utf8>` | Source worksheet name (for XLSX) or `"default"`. |
| `_lb_src_row` | `Int32` | 1-based row coordinate in the original file. |
| `_lb_src_col` | `Int32` | 1-based column coordinate in the original file. |
| `_lb_plate_pos` | `Utf8` (nullable) | Canonical plate well coordinate (e.g., `"A01"`–`"H12"` or `"A01"`–`"P24"`). |
| `_lb_value_flags` | `Map<Utf8, UInt8>` or per-value flag column | Exact cell-state bitmask distinguishing `VALID (0)`, `ZERO (1)`, `EMPTY (2)`, `BELOW_LOD (3)`, `OVERFLOW (4)`, `PARSE_ERROR (5)`. |

> **Why `_lb_value_flags` matters:** In lab assays, `0.0` (a true zero absorbance/count), an empty blank cell (`""`), `"<LOD"` / `"ND"`, `"OVRFLW"`, and `"#DIV/0!"` have completely different scientific meanings. Standard CSV parsers collapse several of these into `NaN`. The `CAT` preserves exact cell semantics all the way to plotting, exclusion summaries, and exported Python scripts.

### 3.3 `SchemaGraph` & Structured Unit Registry

Each column in the `CAT` is described by a `ColumnDescriptor`:

```typescript
type PhysicalType = "numeric" | "categorical" | "temporal" | "plate_coord" | "identifier" | "boolean" | "text";

type SemanticRole =
  | "independent"      // Grouping / predictor variable (Condition, Treatment, Genotype)
  | "dependent"        // Measured response (Signal, Absorbance, Fluorescence, Ct)
  | "replicate_id"     // Replicate index (1, 2, 3) — identifier, NEVER auto-treated as continuous predictor or proof of independence
  | "plate_position"   // Well ID (A1..P24)
  | "dose"             // Concentration / dose axis (eligible for 4PL/5PL)
  | "time"             // Elapsed time / timestamp axis (eligible for time series & kinetic derivatives)
  | "duration"         // Time-to-event duration (eligible for Kaplan-Meier)
  | "event_indicator"  // Binary censoring/event flag (eligible for Kaplan-Meier)
  | "batch"            // Plate/run/batch covariate
  | "metadata"         // Auxiliary descriptive column
  | "ignored";         // Excluded from default views

interface UnitSpec {
  rawText: string;            // Exact extracted label, e.g., "AU", "mV", "µM", "ng/mL"
  normalizedSymbol: string;   // Canonicalized notation (whitespace/unicode normalized, NO unit conversion)
  source: "header_parens" | "header_brackets" | "sub_header_row" | "asm_schema" | "user_assigned" | "none";
}

interface ColumnDescriptor {
  columnId: string;           // Stable internal key (slugified from base header, disambiguated if needed)
  sourceHeader: string;       // Exact original header string, e.g., "Signal (AU)"
  displayName: string;        // Clean label without unit suffix, e.g., "Signal"
  physicalType: PhysicalType;
  semanticRole: SemanticRole;
  unit: UnitSpec;
  origin: "raw_measurement" | "calculated_field" | "plate_unpivot" | "metadata_extracted";
  profile: ColumnProfile;     // nTotal, nValid, nZero, nEmpty, nInvalid, nDistinct, min, max, quantiles
  inference: {
    confidence: number;       // 0.0 – 1.0
    evidence: string[];       // Human-readable rationale ("Header matches unit pattern '(AU)'", "Low cardinality 2/6")
    requiresConfirmation: boolean;
    userConfirmed: boolean;
  };
}
```

---

## 4. Three-Tier Data-Agnostic Ingestion Pipeline

```mermaid
flowchart TD
    Input["Raw Dropped File\n(Bytes + Filename)"] --> ActiveRecipe{"Active Recipe\nSelected?"}

    ActiveRecipe -- "Yes" --> Tier3["Tier 3: Recipe Replay Gate"]
    ActiveRecipe -- "No" --> SigCheck["Tier 1: Deterministic Instrument\nSignature Sniffer"]

    SigCheck -- "Unique Verified Match" --> Allotropy["Parse with allotropy\n(ASM JSON -> CAT)"]
    Allotropy -- "Success" --> Profile["Profile & Role Inference"]
    Allotropy -- "Parse Error" --> Coherent{"Coherent Table\nDetectable?"}
    Coherent -- "Yes" --> Tier2["Tier 2: Heuristic Tabular\n& Matrix Sniffer"]
    Coherent -- "No" --> Unsupported["Surface Explicit\nUnsupported-Layout Diagnostic"]

    SigCheck -- "No Match / Ambiguous" --> Tier2
    Tier2 --> Profile

    Profile --> AutoReady{"High Confidence &\nNo Ambiguity?"}
    AutoReady -- "Yes" --> ConfirmFast["Preview & Confirm\n(<= 2 Clicks -> Home)"]
    AutoReady -- "No" --> ConfirmReview["Guided Review UI\n(Sheet / Header / Role / Unit Disambiguation)"]

    ConfirmFast --> CATOut["Confirmed CAT + SchemaGraph"]
    ConfirmReview --> CATOut

    Tier3 --> ContractCheck{"Contract Match?\n(Parser, Layout, Required Fields,\nTypes, Exact Units)"}
    ContractCheck -- "Pass (reordered/extra cols OK)" --> CATOut
    ContractCheck -- "Conflict (unit mismatch,\nmissing/duplicate field)" --> KeepOld["Keep Previous Board Intact\n+ Open Diff Review Modal"]
```

### 4.1 Tier 1 — Native Instrument Parsers (`allotropy` / ASM)

1. **Deterministic Fingerprinting (No Blind Guessing):** Before invoking `allotropy`, LabBoard runs a lightweight signature classifier inspecting file magic bytes, BOM/encoding, preamble vendor strings, and structural markers.
2. **Unique Match Requirement:** Only invoke an `allotropy` vendor adapter when a **unique, high-confidence signature** matches. Ambiguous near-matches fall back to Tier 2 or explicit vendor confirmation.
3. **ASM-to-CAT Projection:** `allotropy` outputs an Allotrope Simple Model (ASM) JSON document. A schema-driven projector flattens ASM measurement aggregates into the `CAT`, preserving exact QUDT/ASM units, well locations (`location identifier`), measurement timestamps, and sample IDs, while parking instrument metadata in `DatasetEnvelope.extractedMetadata`.
4. **Controlled Failure Fallback:** If native parsing fails, LabBoard inspects whether a coherent 2D table exists. If yes, it routes to Tier 2 review with an explanatory warning; if no, it reports the unsupported layout cleanly instead of rendering garbage rows.

### 4.2 Tier 2 — Heuristic Tabular & Plate-Matrix Sniffer (`CSV`, `TSV`, `XLSX`)

When no native instrument parser applies, the sniffer executes six deterministic stages:

1. **Decoding & Framing:** Detect UTF-8 (with/without BOM) vs. UTF-16/Latin-1, line endings, quoted fields, and delimiter (`comma`, `tab`, `semicolon`, `pipe`) using structural consistency scoring across the first $k$ non-empty rows.
2. **Worksheet & Block Segmentation (XLSX / Multi-Block CSV):**
   - Enumerate non-empty sheets and identify rectangular data blocks separated by blank rows or metadata key-value preambles (e.g., `Instrument: Synergy H1`, `Read Date: 2026-10-01`).
   - Extract preamble lines into `DatasetEnvelope.extractedMetadata`.
   - If multiple candidate sheets or data blocks exist, prompt the user to select the target block.
3. **Plate-Matrix Detection (96-Well `8×12` & 384-Well `16×24`):**
   - Scan candidate blocks for canonical row labels (`A–H` or `A–P`) paired with column indices (`1–12` or `1–24`), checking both standard and transposed orientations.
   - Validate duplicate well coordinates (hard warning/error) and distinguish `0`, empty, and non-numeric tokens (`OVRFLW`, `NaN`, `<LOD`).
   - Unpivot confirmed matrices into tidy `CAT` rows with `_lb_plate_pos`, `plate_row`, `plate_col`, `value`, and `_lb_src_row`/`_lb_src_col`.
4. **Multi-Row Header Folding & Unit Extraction:**
   - Detect stacked header rows (e.g., Row 1: `Signal`, Row 2: `(AU)` or merged Excel super-headers) and fold them into deterministic compound headers.
   - Parse units via structured grammar patterns: `Name (unit)`, `Name [unit]`, `Name, unit`, or dedicated unit sub-row — populating `UnitSpec` without stripping provenance of `sourceHeader`.
   - Identify calculated/formula fields (Excel formula cells or headers like `Mean`, `SD`, `%CV`, `Ratio`) and tag `origin: "calculated_field"` so raw measurements aren't silently averaged with pre-aggregated summary rows.
5. **Semantic Role Inference Engine:**
   - Combines deterministic heuristics to score each column's candidate `SemanticRole`:
     - **Identifier / Replicate Detector:** Columns named `Replicate`, `Rep`, `Sample ID`, `Well`, or repeating small integer sequences (`1, 2, 3`) within each category are scored as `replicate_id` (preventing accidental numeric regression against replicate index).
     - **Independent Variable Detector:** Categorical or low-cardinality discrete columns (`Condition`, `Group`, `Treatment`, `Strain`) with balanced replication across observations.
     - **Dependent Variable Detector:** High-precision numeric measurement columns carrying units or continuous variance (`Signal`, `OD`, `RFU`, `Absorbance`, `Ct`).
     - **Specialized Axis Detectors:** `dose`/`concentration` (geometric/log-spaced numeric series + concentration units like `nM`, `µM`, `mg/mL`), `time` (monotonic timestamps or time units `s`, `min`, `h`), `plate_position` (regex `^[A-P]0?[1-9]|1[0-9]|2[0-4]$`), `duration`/`event_indicator` (paired time + binary `0/1` or `censored/event`).
   - Fuzzy header matching is strictly advisory (`requiresConfirmation: true`) unless confirmed by the user.
6. **Two-Click Confirmation UX:**
   - Displays original headers, extracted units, first $N$ rows (preserving exact raw tokens), and proposed role pills.
   - When suggestions are unambiguous, the user confirms in 1 click (2 clicks total from drop to Home dashboard).

### 4.3 Tier 3 — Deterministic Recipe Replay & Contract Gate

When replaying a saved `BoardRecipe` on a new file:

| Condition on Incoming File | Replay Behavior |
| :--- | :--- |
| Required columns present, exact type & unit match, **reordered columns** | **Auto-replay** seamlessly; recompute all Home + Group Tab views. |
| Required columns present + **unrelated extra columns** | **Auto-replay** seamlessly; ignore extra columns unless user adds them. |
| **Unit mismatch** (e.g., `Signal (mV)` replacing `Signal (AU)`) | **HARD GATE:** Abort board replacement, keep previous board & saved recipe intact, open diff modal explaining the unit conflict. |
| **Missing required field**, **renamed field**, **duplicated required header**, or **incompatible type** | **HARD GATE:** Abort replacement, keep previous board intact, open targeted mapping review with fuzzy suggestions clearly marked as suggestions. |
| **Unknown recipe schema version** or **broken view/transform references** | **REJECT** recipe before replacing board, with structured validation errors. |

---

## 5. Multi-Stage Analysis & Derivation Fabric (Stages 1 → 4+)

To resolve the multi-stage processing model outlined in [ideas.txt](../ideas.txt) and [IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md), the analytical core is modeled as a **Directed Acyclic Graph (DAG)** of pure, composable `AnalysisOperator` nodes partitioned into four progressive stages.

```mermaid
flowchart LR
    CAT["Confirmed CAT\n+ SchemaGraph"] --> T["Pure Transform Pipeline\n(Filter / Normalize / Baseline / Log)"]
    T --> S1["Stage 1: Direct Observation\n& Variable-Mapped Views"]
    T --> S2["Stage 2: Summaries, Assumption\nChecks, Comparisons & OLS"]
    T --> S3["Stage 3: Nonlinear Curves (4PL/5PL),\nSurvival (KM) & Kinetic Derivatives"]
    T --> S4["Stage 4+: Extensible Statistical\nModel Plugins (GLM / PCA / Batch QC)"]

    S1 --> Board["Home & Group Tabs"]
    S2 -. "Isolated Overlay\n(Failure never clears S1)" .-> Board
    S3 -. "Isolated Overlay\n(Failure never clears S1/S2)" .-> Board
    S4 -. "Opt-in Model Panels" .-> Board
```

### 5.1 Declarative `AnalysisOperator` Interface

Every statistical method or derived computation implements a single uniform contract:

```typescript
interface AnalysisOperator {
  operatorId: string;           // e.g., "stage2.ttest_ind", "stage3.dose_response_4pl"
  stage: 1 | 2 | 3 | 4;
  version: string;
  requiredRoles: RoleConstraint[];
  checkEligibility(schema: SchemaGraph, params: OperatorParams): EligibilityResult;
  checkAssumptions(table: ArrowTable, params: OperatorParams): AssumptionReport;
  execute(table: ArrowTable, params: OperatorParams): AnalysisResult;
  emitPython(binding: CodeGenContext, params: OperatorParams): PythonCodeBlock;
}
```

### 5.2 Stage Definitions & Scientific Guardrails

#### Stage 1 — Direct Variable Mapping & Individual Observation Visibility
- **Purpose:** Render the data *as measured* against confirmed independent variables with zero modeling assumptions.
- **Outputs:** Grouped bar with individual points, strip plot, box plot, violin plot (suppressing undefined KDE densities when $n$ is too small or variance is zero), 96/384-well plate heatmap (verifying corners and blanks), time series (sorting within each series while keeping series separate), and raw scatter plot.
- **Invariant:** Stage 1 views always show sample counts and preserve repeated identical values (jittered/beeswarmed rather than collapsed).

#### Stage 2 — First-Order Statistical Summaries, Comparisons & Linear Models
- **Error Bars & Descriptive Summaries:** Mean, median, sample SD (`ddof=1`), SEM, 95% CI, and explicit included `N` per group. Labels always state the exact dispersion metric and `N` (never unlabeled error bars).
- **Hypothesis Testing (`t-test`, `ANOVA`, non-parametric alternatives):**
  - Requires explicit confirmation of experimental design, independence, method variant (e.g., Welch's vs. Student's t-test, paired vs. unpaired), and missing-value policy.
  - **Independence rule:** A `replicate_id` column alone *never* proves biological independence (it could be technical replicates); LabBoard requires explicit user confirmation before reporting inferential p-values.
  - Runs applicable diagnostic checks (sample size per group, variance equality / Levene, normality / Shapiro-Wilk where valid) and attaches transparent badges alongside p-values.
- **Linear Regression (`scipy.stats.linregress`):**
  - Reports slope, intercept, $R^2$, p-value, and standard error.
  - Explicitly **withholds the fit** (preserving the Stage 1 scatter plot) if the predictor is constant ($\text{Var}(x) = 0$) or has fewer than 3 valid pairs.

#### Stage 3 — Higher-Order Parametric, Time-to-Event & Signal-Derivative Models
Stage 3 covers both domain-specific nonlinear modeling and the continuous signal-derivative workflows noted in `ideas.txt`:

1. **4PL & 5PL Dose-Response Curves:**
   - Explicitly defines mathematical model equations before fitting via `scipy.optimize.curve_fit`:
     - 4PL: $y = d + \frac{a - d}{1 + (x / c)^b}$
     - 5PL: $y = d + \frac{a - d}{(1 + (x / c)^b)^g}$
   - Requires confirmed `dose` ($x > 0$ for log-dose) and `dependent` response roles, sensible multi-start initial parameter estimation, finite bounds, and covariance/convergence checks. Flags non-convergence cleanly and withholds curve overlay without hiding raw dose points.
2. **Kaplan–Meier Survival Analysis:**
   - Requires confirmed `duration` ($\ge 0$) and binary `event_indicator` coding (explicit mapping of event vs. right-censored values).
   - Handles ties and right-censoring explicitly; validated against reference outputs.
3. **Numerical Derivatives & Kinetic Rate Curves (Opt-In for Continuous Signal Data):**
   - Addresses the "second derivative / third derivative" requirement in `ideas.txt` for signal-based lab assays (e.g., qPCR melting-curve peaks $-dF/dT$, microbial growth inflection points $d^2y/dt^2 = 0$, titration endpoints).
   - **Gated eligibility:** Only offered when the independent axis is confirmed continuous & ordered (`time`, `temperature`, `wavelength`, `volume`) with sufficient sampling density.
   - Uses explicit, user-visible smoothing parameters (Savitzky–Golay window length & polynomial order) before computing $dy/dx$, $d^2y/dx^2$, and $d^3y/dx^3$, displaying exact window/order provenance on the chart and in exported Python.

#### Stage 4+ — Extensible Advanced Statistical Plugin Fabric
- Architected around the `AnalysisOperator` registry so future models (two-way ANOVA, mixed-effects models, PCA/UMAP, Z'-factor & plate QC drift metrics, Bland–Altman) drop into the DAG with zero changes to ingestion, tab composition, recipe persistence, or Python export.

### 5.3 Failure Isolation & Replay Invalidation

On every dataset reload or recipe replay:
1. All Stage 2/3/4 annotations from the prior dataset are **immediately invalidated**.
2. Stage 1 views compute and render first.
3. Stage 2/3 operators re-run their eligibility and assumption checks on the new `CAT`.
4. If an operator fails (e.g., new file has a constant predictor, non-convergent 4PL, or $n < 2$ in a group), Stage 1 remains visible, the stale statistical overlay is removed, and a structured diagnostic badge explains exactly why the result was withheld.

---

## 6. Dashboard Composition, View Recommendation & Group Tabs

### 6.1 Eligibility & Ranking Engine (Home Dashboard)

Home populates with **3 to 5 eligible views** (fewer when the data only supports fewer). Views are ranked deterministically:

1. **Priority 1 — Confirmed Specialized Layout Views:** E.g., 96/384-well `plate_position` $\rightarrow$ Plate Heatmap ranked #1.
2. **Priority 2 — Individual-Observation Views Exposing Assigned Variables:** Grouped bar with individual points + strip plot for `independent (categorical)` + `dependent (numeric)`; scatter for two numeric fields; multi-series line for `time` + `dependent`.
3. **Priority 3 — Complementary Distribution / Higher-Stage Views:** Box plot, violin plot (suppressed when density is undefined), or eligible Stage 2/3 model views once roles are confirmed.

| Confirmed Roles / Layout | Eligible Views | Guardrails |
| :--- | :--- | :--- |
| Categorical `independent` + numeric `dependent` | Grouped bar + points, strip, box, violin | Preserve exact counts & repeated values; suppress undefined violin densities. |
| `plate_position` + numeric `dependent` | 96/384-well Heatmap | Verify corners (`A1`, `H12`/`P24`) and visually distinguish `0` vs. blank vs. invalid cells. |
| `time` + numeric `dependent` | Time series | Sort by `time` within each series; never connect across distinct series. |
| Two numeric fields (`independent` + `dependent`) | Scatter (+ optional Stage 2 OLS) | Retain raw scatter points if regression fails or predictor is constant. |
| `dose` + numeric `dependent` | Log-dose scatter (+ optional Stage 3 4PL/5PL) | Handle zero-dose controls explicitly; flag non-convergence. |
| `duration` + `event_indicator` | Kaplan–Meier step curve | Explicit event/censor coding legend and at-risk counts. |

### 6.2 Separation of Experimental Groups vs. Dashboard Group Tabs

To prevent a common UX and data-modeling bug:
- **`ExperimentalGroup`** is a data-level concept (distinct values of an `independent` column, such as `Control`, `Drug_10uM`).
- **`DashboardGroupTab`** is a user-curated workspace tab (e.g., `"QC Overview"`, `"Dose Curves"`, `"Summary Metrics"`) containing a user-selected subset of `ViewSpec` IDs and `MetricSpec` IDs.
- **Home** retains the full default dashboard while named Group Tabs render only their selected plots and metrics; replaying a new file recomputes **Home and every named Group Tab** simultaneously from the new `CAT`.

---

## 7. Recipe Contract & Reproducible Export Architecture

### 7.1 Versioned JSON `BoardRecipe` Contract (`schemaVersion: "1.0"`)

A `BoardRecipe` persists **only** structural metadata, bindings, transforms, analysis specs, and layout references — **never raw input rows or computed results**.

```json
{
  "schemaVersion": "1.0",
  "recipeId": "rcp_elisa_standard_v1",
  "name": "ELISA Signal vs Condition",
  "ingestionContract": {
    "expectedTier": "tier2_tabular",
    "layoutGeometry": "tidy_table",
    "requiredFields": [
      {
        "columnId": "condition",
        "sourceHeader": "Condition",
        "physicalType": "categorical",
        "semanticRole": "independent",
        "unitNormalized": ""
      },
      {
        "columnId": "replicate",
        "sourceHeader": "Replicate",
        "physicalType": "identifier",
        "semanticRole": "replicate_id",
        "unitNormalized": ""
      },
      {
        "columnId": "signal",
        "sourceHeader": "Signal (AU)",
        "physicalType": "numeric",
        "semanticRole": "dependent",
        "unitNormalized": "AU"
      }
    ],
    "allowExtraColumns": true,
    "allowReorderedColumns": true
  },
  "transforms": [],
  "analyses": [
    {
      "analysisId": "summary_signal_by_condition",
      "operatorId": "stage2.group_summary",
      "inputs": { "group": "condition", "value": "signal" },
      "params": { "dispersion": "sd", "ddof": 1, "missingPolicy": "exclude_with_count" }
    }
  ],
  "views": [
    {
      "viewId": "view_bar_points",
      "kind": "grouped_bar_points",
      "encodings": { "x": "condition", "y": "signal", "id": "replicate" },
      "overlayRefs": ["summary_signal_by_condition"]
    },
    {
      "viewId": "view_strip",
      "kind": "strip_plot",
      "encodings": { "x": "condition", "y": "signal", "id": "replicate" },
      "overlayRefs": []
    }
  ],
  "metrics": [
    {
      "metricId": "metric_mean_by_condition",
      "analysisRef": "summary_signal_by_condition",
      "field": "mean"
    }
  ],
  "tabs": {
    "home": { "viewIds": ["view_bar_points", "view_strip"], "metricIds": ["metric_mean_by_condition"] },
    "groups": [
      {
        "tabId": "tab_qc_strip",
        "title": "Strip & Means",
        "viewIds": ["view_strip"],
        "metricIds": ["metric_mean_by_condition"]
      }
    ]
  }
}
```

**Validation Rules on Load:**
- Reject unknown `schemaVersion` values.
- Validate referential integrity (`overlayRefs`, `analysisRef`, `viewIds`, `metricIds` must resolve).
- Reject any recipe containing embedded raw row arrays or stale cached statistics.

### 7.2 Single-Source-of-Truth Python Script Export

Skeptical researchers must be able to audit every calculation outside the browser. Rather than maintaining a separate "export template" that drifts from browser logic:

1. **Shared Declarative IR:** Both the in-browser Pyodide runtime and the **Export Python Script** generator consume the exact same `BoardRecipe` IR (`ingestionContract`, `transforms`, `analyses`, `views`).
2. **Generated Script Structure:**
   - Header comment pinning exact package versions (`pandas`, `numpy`, `scipy`, `plotly`, `allotropy` when used) matching the browser Pyodide runtime.
   - Clean `argparse` CLI accepting `--input <path>` and `--out-dir <dir>` (never hardcoding local browser paths or embedding raw data).
   - Identical unit/schema assertions (raises `ValueError` on unit mismatch just like the browser).
   - Identical transform, SciPy calculation, and Plotly figure construction steps.
3. **Automated Parity Test (M5 Gate):** CI runs the exported Python script in a clean desktop Python environment on each synthetic fixture and asserts row counts, exclusions, units, series values, and statistical outputs match browser results within defined numerical tolerances.

### 7.3 Publication Figure Export Pipeline

- **SVG Export:** Native Plotly vector export preserving editable text labels, axes, error bars, and annotations.
- **300-DPI PNG Export:** Exact print-dimension pixel math: $\text{px}_w = \text{inches}_w \times 300$, $\text{px}_h = \text{inches}_h \times 300$ (e.g., $6 \times 4\text{ in} \rightarrow 1800 \times 1200\text{ px}$).
- **PDF Export:** Plotly.js does not natively emit PDF; M0 validates a strictly local client-side `SVG -> PDF` conversion pipeline (e.g., `svg2pdf.js` + `jsPDF` with embedded fonts) so vector figures remain crisp without any server round-trip.

---

## 8. Performance, Memory & Local-First Security Architecture

### 8.1 Memory Lifecycle & Budgets

- **Single Active Dataset Policy:** Only one `NormalizedDatasetBundle` resides in memory at a time. Loading a new dataset explicitly frees prior Arrow tables, drops DuckDB temporary tables (`DROP TABLE IF EXISTS cat_active`), and invokes `gc.collect()` in Pyodide.
- **Target Interactive Budgets (to be benchmarked in M0):**
  - Typical lab export (1 KB – 5 MB CSV/XLSX): Mapping preview < 500 ms (via DuckDB-Wasm); Stage 1/2 render < 1 s after warm Pyodide boot.
  - Large plate/time-series export (up to 50 MB CSV): Streaming DuckDB profiling without main-thread freezes; downsampled/WebGL scatter (`scattergl`) fallback when point counts exceed SVG thresholds while preserving exact full-dataset statistics.

### 8.2 Cold-Start Mitigation (Progressive Hydration)

Pyodide + SciPy/Pandas/Allotropy WASM wheels can weigh 30–60 MB on cold load. LabBoard mitigates startup latency via:
1. **Service Worker + Cache Storage:** Cache version-pinned Pyodide and DuckDB-Wasm assets locally after first visit for near-instant repeat loads and full offline operation.
2. **Progressive Boot:** Load DuckDB-Wasm first (~1–2 MB) so file drop, CSV/TSV preview, and 2-click mapping confirmation work immediately while Pyodide initializes in the background.

### 8.3 Local-First Privacy & Zero-Egress Enforcement

- **Strict Content-Security-Policy (CSP):** Once static app/WASM bundles are served from same-origin (or local cache), enforce `connect-src 'self'` (or `'none'` in offline bundle mode) and prohibit third-party analytics, error-tracking SDKs, or external font/CDN fetches that could leak file context.
- **Automated Network-Blocked E2E Gate (M0–M6):** Playwright tests load the app, block all network traffic (`page.route('**/*', route => route.abort())`), and verify full CSV ingestion, stats, visualization, recipe replay, and export succeed cleanly. A parallel connected test asserts **zero outbound requests** contain filenames, headers, cell values, or results.

---

## 9. Verification Strategy & Tolerance Matrix

Every milestone validates the fabric against deterministic synthetic fixtures stored under `tests/fixtures/` (never real unpublished lab data):

| Test Suite | Milestone | Pass Criteria |
| :--- | :--- | :--- |
| **Offline & Zero-Egress Gate** | M0–M6 | Full CSV workflow passes with network blocked; zero data leakage in connected runs. |
| **Arrow Handoff Integrity** | M0 | DuckDB-Wasm $\leftrightarrow$ Pyodide Arrow transfer preserves exact row, missing-value, and distinct-value counts. |
| **3-File Repeat & Unit Conflict** | M1 | Reordered columns auto-replay (`Means 4,5 -> 8,10`; `SD 2 -> 4`); `Signal (mV)` replacing `Signal (AU)` halts replacement and preserves prior board + recipe. |
| **Matrix & Cell-State Fidelity** | M2 | 96- and 384-well matrices preserve orientation, detect duplicate wells, retain `_lb_src_row`/`_lb_src_col`, and distinguish `0`, empty, and invalid cells. |
| **Statistical Reference Parity** | M4 | SD/SEM/95% CI, t-test, ANOVA, OLS, 4PL/5PL, Kaplan–Meier match independently verified reference values within $\le 10^{-6}$ relative tolerance (or documented nonlinear fit tolerance) and gracefully handle invalid inputs. |
| **Browser ↔ Python Export Parity** | M5 | Exported Python script runs in clean desktop environment and matches browser rows, exclusions, units, series, and statistics. |
| **Figure Export Verification** | M5 | SVG/PDF retain vector elements & unclipped labels; 6×4 in 300-DPI PNG is exact `1800 × 1200 px`. |

---

## 10. Open Architectural Questions & M0/M4 Research Tracks

The following items are intentionally tracked as empirical experiments rather than unverified assumptions:

1. **`allotropy` Wheel Compatibility in Pyodide (M0):** Verify whether `allotropy` and its full transitive dependency tree install cleanly in Pyodide (pure-Python wheels vs. compiled C extensions) and measure cold-start memory/time impact. If any sub-dependency lacks a WASM wheel, evaluate isolating pure-Python ASM parsers or bundling lightweight TypeScript/Python parsers for top pilot plate-reader formats first.
2. **Client-Side Vector PDF Generation (M0/M5):** Benchmark local `SVG -> PDF` conversion fidelity (font metrics, math symbols like `µM`, `±`, Greek letters, rotated axis labels) across Chromium, Safari, and Firefox.
3. **Arrow Major Version Alignment (M0):** Verify exact compatible versions of `@duckdb/duckdb-wasm`, `apache-arrow`, and Pyodide's Arrow/Pandas bridge before locking dependencies.
4. **Stage 2/3 Numerical Differentiation Defaults (M4):** Complete domain research on default Savitzky–Golay parameters and peak/inflection-point detection heuristics for qPCR melt curves vs. kinetic absorbance curves before enabling Stage 3 derivatives by default.
