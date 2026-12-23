# Research & Evaluation: Heterogeneous Multi-Machine Lab Data Fabric

**Status:** Approved Research Baseline  
**Scope:** Multi-machine dataset heterogeneity, scientific boundaries, metadata standards synthesis, and runtime stack selection for `labboard_fabric`.  
**Related Docs:** [Data-Agnostic Fabric Architecture](../architecture/data-agnostic-fabric.md) · [Alternatives & Licensing Research](alternatives-and-licensing.md) · [AGENTS.md](../../AGENTS.md) · [README.md](../../README.md) · [IMPLEMENTATION_PLAN.md](../../IMPLEMENTATION_PLAN.md)

---

## 1. Beyond Collapsed Spreadsheets: Real Multi-Machine Lab Heterogeneity

Early lab-tooling designs often assume that scientific data pain comes mainly from messy spreadsheets (merged headers or 96-well grids).
In real research workflows, that captures only half the problem.
Modern studies routinely combine **heterogeneous structured and semi-structured datasets** exported by different instruments, software versions, and human clinical logs.

Consider a representative neuroimaging study that combines three local files:

| Source File | Format | Characteristics & Structural Differences |
| :--- | :--- | :--- |
| **Siemens 3T MRI Export** (`siemens_mri.csv`) | Flat CSV | Header-embedded units (`TR (ms)`, `hippocampus_vol [mm3]`), leading-zero subject IDs (`subject_id` like `"0042"`), numeric zeros alongside `NA`, and Siemens-only fields (`qc_passed`, `notes`). |
| **GE 3T MRI Export + Sidecar** (`ge_mri.json`, `ge_mri_sidecar.json`) | Semi-structured JSON + BIDS sidecar | Nested JSON acquisition objects (`acq.tr`, `acq.te`), prefixed subject codes (`subject_code` like `"SUB-0042"`), `hippocampal_volume`, nested array flags (`qc_flags`), and units/descriptions stored outside the table in a JSON sidecar (`acq.tr` in `s`, `hippocampal_volume` in `mm³`). |
| **Clinical Cohort Workbook** (`clinical_cohort.xlsx`) | Multi-sheet XLSX | Separate worksheets for demographics and longitudinal biomarkers, leading-zero participant IDs (`participant_id`), and `1:1` vs. `1:N` entity cardinalities against scan records. |
| **Auxiliary Sensor Export** (`sensor_edge_cases.tsv`) | Tab-delimited TSV | Mixed numeric values and censored tokens (`"<LOD"`), explicit zero readings, and headers containing slashes, spaces, brackets, and `%`. |

These files diverge along **four independent axes**:

1. **Differing attribute sets:** Each machine emits exclusive calibration, hardware, or protocol columns that have no counterpart on another instrument.
2. **Naming conventions:** Equivalent physical measurements appear under different identifiers (`TR (ms)` vs. `acq.tr`, `subject_id` vs. `subject_code` vs. `participant_id`).
3. **Unit placement and scale:** Units may live inside column headers (`(ms)`, `[mm3]`), inside external JSON sidecars (`Units`), or remain unspecified. Two instruments can even report the same physical quantity in incompatible units (`ms` vs. `s`, `mV` vs. `AU`).
4. **Entity key formatting and cardinality:** Joining imaging outputs with clinical metadata must reconcile key format drift while distinguishing valid `1:1` or `N:1` lookups from destructive `M:N` fan-out.

Forcing these inputs into one rigid upfront schema either discards valuable instrument-exclusive attributes or silently corrupts measurements.

---

## 2. The Strict Scientific Boundary

LabBoard adopts a strict separation between **data engineering infrastructure** and **scientific judgment**.

> **Core Boundary Rule:** LabBoard does **not** perform the researcher's scientific job. It makes heterogeneous lab data visible, structured, auditable, and dashboard-ready without making hidden scientific decisions.

### What LabBoard Never Does

- **Never silently merge attributes:** Two columns with similar names (`hippocampus_vol [mm3]` and `hippocampal_volume`) stay separate until a researcher explicitly approves an alignment specification.
- **Never silently convert units:** Unit mismatches (`ms` vs. `s`, `AU` vs. `mV`) halt automatic alignment with a structured `UnitConflictError` instead of applying hidden scaling factors.
- **Never silently drop machine-exclusive fields:** Vertical alignments retain unmapped machine-specific columns by default (`include_unmapped_attributes=True`) so hardware covariates remain inspectable.
- **Never invent domain equivalence:** Heuristic similarity scores and key-overlap suggestions are strictly advisory candidates, never automatic ground truth.
- **Never corrupt cell semantics:** Leading-zero identifiers (`"0042"`) never cast to integers (`42`), numeric `0` never collapses into `NULL`, and mixed tokens like `"<LOD"` stay preserved as `TEXT` with explicit `coercion_warnings`.
- **Never allow silent join fan-out:** Horizontal links compute full match and cardinality diagnostics and block `M:N` row multiplication (`LinkIntegrityError`) unless explicitly overridden.

### What LabBoard Does

1. **Agnostically ingests** `CSV`, `TSV`, `XLSX`, `JSON`/`JSONL`, and BIDS-style JSON sidecars into immutable SQLite tables with SHA-256 fingerprints and row-level provenance.
2. **Profiles and catalogs** every attribute (types, null/zero counts, uniqueness, quantiles, top frequencies, unit hints, candidate keys, and dashboard roles).
3. **Suggests candidate relationships** (vertical attribute alignments and horizontal entity links) with transparent scores, unit checks, and human-readable rationale.
4. **Materializes explicit, non-destructive organization views** as SQL views over immutable raw tables, producing a uniform `OrganizedViewDescriptor` for downstream dashboards and statistical stages.

---

## 3. Research Synthesis: Standards & Organization Patterns

LabBoard's fabric design synthesizes four proven data-management patterns rather than inventing ad-hoc conventions.

### 3.1 BIDS Sidecar Metadata

The **Brain Imaging Data Structure (BIDS)** specification pairs data files with companion JSON sidecars that record instrument-level parameters (`Manufacturer`, `MagneticFieldStrength`) and per-column metadata (`Units`, `Description`).

- **How LabBoard applies it:** `ingest_file(..., sidecar_path=...)` attaches dataset-level scalar metadata to `DatasetRecord.sidecar_metadata` and maps per-field `Units` and `Description` onto each `AttributeProfile`.
- **Conflict safety:** If both a column header (`TR (ms)`) and its sidecar (`"Units": "s"`) define different units, LabBoard records a deterministic unit hint and appends an explicit warning to `coercion_warnings`.

### 3.2 Frictionless Data Packages & Table Schema

The **Frictionless Data** ecosystem models tabular resources with self-contained JSON metadata: source paths, content hashes, formats, logical types, and descriptive fields.

- **How LabBoard applies it:** Every ingested dataset and organized view serializes cleanly via frozen Pydantic v2 models (`DatasetRecord`, `AttributeProfile`, `OrganizedViewDescriptor`) stored in SQLite metadata tables (`_lb_datasets`, `_lb_views`). Downstream consumers inspect typed catalog descriptors without re-parsing raw files.

### 3.3 Schema-on-Read Catalogs

Schema-on-Write pipelines reject valid lab exports whenever a vendor adds a column, renames a header, or emits a text flag (`"<LOD"`) in a numeric field.
**Schema-on-Read** separates immutable raw capture from analytical interpretation.

- **How LabBoard applies it:** Every raw file lands verbatim in `raw__<dataset_id>` with `_lb_dataset_id` and `_lb_source_row`. Profiling infers `sqlite_type`, `logical_type`, `DashboardRole` (`identifier`, `dimension`, `measure`, `temporal`, `metadata`), and `is_candidate_key` without mutating raw values.

### 3.4 Human-in-the-Loop (HITL) Organization: Vertical Alignment vs. Horizontal Linking

Combining heterogeneous lab files involves two fundamentally different relational operations that generic tools frequently conflate:

```mermaid
flowchart LR
    subgraph Raw["Immutable Raw Catalog (Schema-on-Read)"]
        D1["Siemens 3T MRI\n(CSV)"]
        D2["GE 3T MRI\n(JSON + Sidecar)"]
        D3["Clinical Cohort\n(XLSX)"]
    end

    subgraph Suggest["Advisory Suggestion Engine"]
        S1["Alignment Candidates\n(Name + Type + Unit Check)"]
        S2["Entity Link Candidates\n(Key Overlap + Cardinality)"]
    end

    subgraph HITL["Researcher-Approved Specs"]
        VSpec["AlignmentSpec\n(Vertical UNION ALL)"]
        HSpec["EntityLinkSpec\n(Horizontal LEFT / INNER JOIN)"]
    end

    subgraph Views["Non-Destructive Organized Views"]
        VView["Aligned Multi-Scanner View\n(Exclusive Cols + Coverage Matrix)"]
        HView["Linked Study View\n(LinkDiagnostics + M:N Guard)"]
        Desc["Uniform OrganizedViewDescriptor\n(Dashboard-Ready Contract)"]
    end

    D1 --> S1
    D2 --> S1
    S1 -. "Researcher confirms" .-> VSpec
    D1 --> VSpec
    D2 --> VSpec
    VSpec --> VView

    VView --> S2
    D3 --> S2
    S2 -. "Researcher confirms" .-> HSpec
    VView --> HSpec
    D3 --> HSpec
    HSpec --> HView

    VView --> Desc
    HView --> Desc
```

| Dimension | Vertical Attribute Alignment (`UNION ALL`) | Horizontal Entity Linking (`LEFT` / `INNER JOIN`) |
| :--- | :--- | :--- |
| **Question answered** | "How do comparable records from Machine A and Machine B stack into one cross-machine table?" | "How do measurements from Dataset A attach to subject/sample metadata in Dataset B?" |
| **SQL primitive** | `UNION ALL` over explicitly aligned concepts plus preserved unmapped columns. | `LEFT JOIN` (default, non-dropping) or explicit `INNER JOIN` on declared key pairs. |
| **Primary integrity hazard** | Silent unit mismatch (`ms` stacked onto `s`) or silent loss of machine-exclusive fields. | Silent `M:N` row fan-out inflating sample size `N`, or silent unmatched key loss. |
| **LabBoard guardrail** | `UnitConflictError` blocks incompatible units unless `allow_unit_mismatch=True`; `attribute_coverage` reports per-dataset completeness (`0.0`–`1.0`). | `LinkDiagnostics` reports `1:1`/`N:1`/`1:N`/`M:N` cardinality, coverage ratios, and unmatched key samples; `LinkIntegrityError` blocks `M:N` unless `allow_many_to_many=True`. |

---

## 4. Runtime Stack Evaluation: Python vs. Go vs. Rust

We evaluated candidate implementation stacks for `labboard_fabric` against three ranked priorities:

1. **Priority 1 — Ease of Use:** Approachable codebase for lab-adjacent engineers, seamless interoperability with scientific workflows, and direct parity with reproducible Python script exports.
2. **Priority 2 — Data Integrity:** Strict immutable schemas, exact cell-type fidelity, safe SQL execution, and mature Excel/JSON/CSV parsing.
3. **Priority 3 — Speed:** Fast local ingestion, relational SQL view execution, and vectorized profiling on typical lab datasets (kilobytes to tens of megabytes).

### 4.1 Comparative Matrix

| Criterion | Python 3.12+ (Compiled Hybrid Core) | Go | Rust |
| :--- | :--- | :--- | :--- |
| **1. Ease of Use** | **Highest.** Native language of bioinformatics, neuroimaging, and bench data science; trivial onboarding; exported Python scripts mirror core semantics directly. | **Moderate.** Clean syntax and single binary, but disconnects from the scientific Python ecosystem and script export parity. | **Lowest for rapid lab iteration.** Steep borrow-checker ergonomics and slower iteration on evolving metadata heuristics. |
| **2. Data Integrity** | **High** when paired with frozen **Pydantic v2** models (`extra="forbid"`), strict raw-token ingestion (avoiding `pandas` auto-coercion), and parameterized SQLite queries with quoted identifiers. | **High.** Strong static typing, though Excel (`excelize`) and scientific statistical libraries require extra plumbing and custom validation wrappers. | **Highest at compile time.** Strong algebraic types, though heterogeneous semi-structured lab schemas still require runtime profiling and validation logic. |
| **3. Speed** | **High in practice.** Hot paths run in compiled native code: **SQLite 3.51.1** (C relational engine), **NumPy 2.5** (C/SIMD quantiles & stddev), and **Pydantic v2** (Rust `pydantic-core`). | **High.** Fast compiled execution; SQLite requires CGo or slower pure-Go ports. | **Highest raw throughput.** Ideal for multi-gigabyte streaming, though unnecessary overhead for 1 KB–100 MB local lab exports. |
| **Scientific Ecosystem & Browser Path** | **Best fit.** Runs natively in desktop Python and compiles directly to **Pyodide** (WebAssembly) in the browser alongside **DuckDB-Wasm**. | Weak scientific statistics ecosystem; larger WASM interoperability friction with Python analysis stages. | Compiles to WASM well, but duplicates scientific ingestion/stats logic already standardized in Python (`scipy`, `numpy`, `allotropy`). |

### 4.2 Selected Stack & Architectural Rationale

LabBoard selects **Python 3.12+** using a **compiled-core hybrid architecture** that reuses pre-installed dependencies with zero unnecessary external bloat:

| Component | Version / Runtime | Role in `labboard_fabric` |
| :--- | :--- | :--- |
| **Python stdlib `sqlite3`** | SQLite `3.51.1` (compiled C) | Embedded ACID relational store for immutable `raw__*` tables, metadata catalogs (`_lb_datasets`, `_lb_views`), and non-destructive SQL organization views (`UNION ALL`, `LEFT`/`INNER JOIN`). |
| **`numpy`** | `2.5+` (C / SIMD) | Fast, accurate numerical profiling (`min`, `p25`, `median`, `mean`, `p75`, `max`, `stddev`) over extracted numeric arrays. |
| **`pydantic` v2** | `2.12+` (Rust `pydantic-core`) | Strict, immutable (`frozen=True`, `extra="forbid"`) domain contracts for profiles, dataset records, alignment/link specs, diagnostics, and dashboard descriptors. |
| **`openpyxl`** | `3.1+` | Reliable multi-sheet `.xlsx` cell extraction (`data_only=True`) preserving raw cell types without `pandas` type guessing. |

### 4.3 Portability & Extensibility Guarantees

1. **Zero new heavyweight dependencies:** The entire fabric runs cleanly offline on standard pre-installed Python packages (`sqlite3`, `numpy`, `pydantic`, `openpyxl`).
2. **Pyodide browser portability:** Every chosen runtime dependency (`sqlite3`, `numpy`, `pydantic`, `openpyxl`) is supported in Pyodide, enabling the same ingestion and cataloging rules to execute locally inside the browser with zero data egress.
3. **Clean DuckDB / DuckDB-Wasm adapter seam:** Because `FabricCatalog` encapsulates relation storage, SQL view generation, and column profiling behind clean method boundaries, a future DuckDB or DuckDB-Wasm backend can replace or accelerate SQLite for larger columnar workloads without breaking `models.py`, `AlignmentSpec`, `EntityLinkSpec`, or `OrganizedViewDescriptor`.
