# Research: Alternative Tools, Free/OSS Licensing, and Technical Decisions

**Status:** Approved Reference Notes  
**Scope:** Competitive landscape, license verification for free and open-source use, and high-leverage building blocks mapped to LabBoard milestones (`M0`–`M5`).  
**Related Docs:** [Heterogeneous Data Fabric Research](heterogeneous-data-fabric.md) · [Data-Agnostic Fabric Architecture](../architecture/data-agnostic-fabric.md) · [IMPLEMENTATION_PLAN.md](../../IMPLEMENTATION_PLAN.md) · [AGENTS.md](../../AGENTS.md)

---

## 1. Summary & White Space

No single existing tool combines both halves of LabBoard:

1. **Data fabric (`labboard_fabric`):** Local-first, Schema-on-Read multi-machine ingestion with strict scientific guardrails (leading-zero IDs as `TEXT`, `0` vs. `NULL`, `<LOD` warnings, unit-conflict gating, `M:N` join fan-out block, BIDS sidecars).
2. **User workflow (`M0`–`M5`):** Zero-egress browser execution (Pyodide + DuckDB-Wasm), two-click repeatable JSON recipes, plate-reader parsing (`allotropy`), assay statistics/curve fitting, and standalone Python script export.

### Closest Neighbors

- **Fabric layer:** **LaminDB** (format-agnostic catalog), **DataHarmonizer** (offline browser metadata validation), and **DataJoint 2.0** (attribute-lineage join safety).
- **End-user workflow:** **OriginPro Analysis Templates** / **Orange** (repeatable replay), **SuperPlotsOfData** (transparent browser plots), and **Buckaroo** (inline profiling, provenance graph, and Python code generation).

---

## 2. Free & Open-Source License Verification

All core runtime dependencies for `labboard_fabric` and the planned `M0`–`M5` stack are **free and open-source** for both non-commercial and commercial use.
Avoid embedding commercial-restricted UI widgets or strong-copyleft (`GPL-3.0`) code inside LabBoard.

### 2.1 Current & Planned Stack (Confirmed Free)

| Tool / Library | Role in LabBoard | License | Commercial Use | Notes & Action |
| :--- | :--- | :--- | :--- | :--- |
| **Python stdlib `sqlite3`** | Embedded raw store, catalog, and SQL views (`labboard_fabric`). | PSF / Public Domain | Free | Zero external cost or restriction. |
| **`pydantic` v2** | Frozen immutable domain contracts (`models.py`). | MIT | Free | Permissive. |
| **`numpy`** | Vectorized profiling statistics (`catalog.py`). | BSD-3-Clause | Free | Permissive. |
| **`openpyxl`** | Multi-sheet `.xlsx` ingestion (`ingest.py`). | MIT | Free | Permissive. |
| **DuckDB / DuckDB-Wasm** | Planned `M0` columnar query engine in browser. | MIT | Free | Permissive. |
| **Pyodide** | Planned `M0` Python WebAssembly worker. | MPL-2.0 | Free | Weak copyleft. Only modified MPL files must share source; LabBoard code stays unrestricted. |
| **SciPy** | Planned `M4` stats and curve fitting (`curve_fit`, `ttest_ind`, `f_oneway`). | BSD-3-Clause | Free | Permissive. |
| **Pandas** | Planned `M0`–`M5` optional browser/export compatibility. | BSD-3-Clause | Free | Permissive. Keep raw-token ingestion outside Pandas auto-coercion. |
| **Plotly.js** | Planned `M0`–`M5` local interactive charts. | MIT | Free | Permissive. Verify local SVG-to-PDF conversion separately in `M0`. |
| **`allotropy`** | Planned `M2` Tier 1 native instrument-to-ASM parser. | MIT | Free | Verify separate CC-BY attribution terms for any bundled ASM schemas/ontologies before shipping. |

### 2.2 Candidate Building Blocks & Reference Tools

| Tool / Library | Category | License | Status for LabBoard | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **SQLRooms** (`@sqlrooms/*`) | React + DuckDB-Wasm app shell | MIT | Free — candidate dependency (`M0`) | Verify transitive packages during `M0` `npm` license audit. |
| **Mosaic** (UW IDL) | DuckDB / DuckDB-Wasm linked dashboards | BSD-3-Clause | Free — candidate / pattern (`M0`/`M3`) | Strong reference for coordinated cross-filtering. |
| **AG Grid Community** | Data grid UI | MIT | Free — safe grid option | **Do not** add AG Grid Enterprise (paid commercial license). |
| **Buckaroo** | Notebook profiler + codegen | MIT | Free — reference pattern (`M1`/`M5`) | Borrow inline histograms, provenance graph, and code-export UX. |
| **Datasette** | SQLite web explorer / API | Apache-2.0 | Free — reference pattern (`M1`) | Borrow catalog/table browsing UX over `labboard_fabric` SQLite output. |
| **Pint** | Dimensionality & unit parsing | BSD-3-Clause | Free — optional (`M1`/`M2`) | Use only to *classify* same-dimension vs. incompatible units; never convert silently. |
| **Frictionless** (`frictionless-py`) | Table Schema JSON metadata | MIT | Free — optional interop | Keep compatibility with JSON catalog descriptors. |
| **LinkML** | Semantic metadata schemas | Apache-2.0 | Free — optional export | Useful if labs request ontology-mapped metadata export. |
| **CurveCurator** | 4PL curve QC & FDR | Apache-2.0 | Free — reference algorithm (`M4`) | Study recalibrated F-test / flat-curve rejection before reporting `EC50`/`IC50`. |
| **`marimo`** | Reactive Python + Pyodide notebook | Apache-2.0 | Free — reference UX | Validates Pyodide + DuckDB-Wasm browser ergonomics. |
| **PyGWalker** | Drag-and-drop DataFrame viz | Apache-2.0 | Free — reference UX | Shows drag-and-drop exploration patterns. |
| **LaminDB** | Multimodal lab catalog | Apache-2.0 | Free — reference design | Study lineage and versioned schema concepts. |

### 2.3 License Traps & Paid Tools (Do Not Bundle)

| Tool / Component | License / Model | Why Avoid Bundling |
| :--- | :--- | :--- |
| **`plater`** (R/CRAN) | **GPL-3.0** | Strong copyleft. Study the plate-grid-to-tidy *concept* only; implement LabBoard's Python un-collapser cleanly from scratch. |
| **Handsontable** (used inside `DataHarmonizer`) | Proprietary / paid commercial | `DataHarmonizer` itself is MIT, but Handsontable requires a paid subscription for commercial use. Use AG Grid Community (MIT) or `@sqlrooms/data-table` (MIT) instead. |
| **AG Grid Enterprise** | Proprietary / paid commercial | Restrict grid dependencies to AG Grid Community (MIT). |
| **GraphPad Prism** | Commercial (~$520–$530/yr commercial Standard; ~$260–$265/yr academic; ~$142/yr student; perpetual ~$1,800 academic / ~$4,200 corporate) | Benchmark for features and statistical clarity only. |
| **OriginPro** | Commercial desktop | Reference only for code-free Analysis Template batch replay UX. |
| **Cypher AI (CypherBio)**, **Benchling Connect**, **TetraScience**, **Ganymede Bio**, **Scispot** | Commercial cloud SaaS | Cloud data egress violates LabBoard's local-first boundary; study workflow ergonomics only. |

---

## 3. Alternative Tools Comparison

### 3.1 Scientific Catalogs & Harmonizers (Closest to `labboard_fabric`)

| Tool | Local-First / Privacy | Key Strength | Key Gap vs. LabBoard |
| :--- | :--- | :--- | :--- |
| **LaminDB** | Local or cloud Python | Format-agnostic catalog, ontologies, lineage, Git-like branching. | Pushes Schema-on-Write registries early; code-first for AI/data teams. |
| **DataJoint 2.0** | Local/server DB (MySQL) | Relational workflow DAG; semantic attribute lineage prevents bad joins. | Heavy DB setup and upfront class schemas; not ad-hoc CSV/XLSX drop-in. |
| **Neurobagel** | Local institutional nodes | BIDS + clinical phenotype harmonization with federated query UI. | Neuroimaging-specific; cohort discovery only, no general plotting/alignment views. |
| **DataHarmonizer** | 100% browser / offline | Local metadata grid validator powered by LinkML. | Template entry (Schema-on-Write), not arbitrary multi-machine discovery/alignment. |
| **DataLad (+ Catalog)** | Local-first Git/git-annex | Strong file versioning and static catalog UI. | No profiling, alignment, unit gating, or analysis UI. |
| **OpenRefine / Frictionless** | Local desktop / Python | String clustering/reconciliation and JSON Table Schema specs. | No multi-table `M:N` join guard, unit-conflict gate, or instant assay dashboards. |

### 3.2 Local-First Browser & Dataframe Exploration Tools

| Tool | Runtime | Key Strength | Key Gap vs. LabBoard |
| :--- | :--- | :--- | :--- |
| **`marimo`** | Python + Pyodide/Wasm | Reactive browser notebooks with built-in DuckDB/dataframe views. | Code-first notebook; lacks zero-code lab workflow and scientific guards. |
| **PyGWalker / Graphic Walker** | JS/Wasm + Python | Tableau-style drag-and-drop exploration over DataFrames/DuckDB. | Generic BI charts; no assay stats, curve fitting, or unit/join safety. |
| **SQLRooms** | React + DuckDB-Wasm | Modular zero-backend browser analytics shell with OPFS persistence. | Framework, not a scientific product. |
| **Mosaic (UW IDL)** | DuckDB / DuckDB-Wasm | Sub-second cross-filtered multi-chart browser dashboards. | Visualization layer only; no ingestion guards or stats. |
| **Datasette** | Local Python + SQLite | Instant web UI and JSON API for SQLite databases. | Read/explore only; no unit checking or lab figures. |
| **DuckDB Local UI** | Local DuckDB | Zero-setup SQL notebook + visual column profiles on CSV/JSON/Parquet. | SQL-first generic tool; ignores lab semantics (`<LOD`, leading zeros, sidecars). |
| **Buckaroo / VS Code Data Wrangler** | Local notebook / IDE | Column histograms, null counts, provenance graph, and auto-generated Python code. | Developer-oriented; no multi-dataset alignment/linking or assay plots. |
| **FINOS Perspective** | Arrow / Wasm | High-speed client-side pivot grids and charts. | Financial-grid UX; weak on scientific statistics and curve fitting. |

### 3.3 Assay Visualization, Statistics & Repeatable Templates

| Tool | Cost / Privacy | Key Strength | Key Gap vs. LabBoard |
| :--- | :--- | :--- | :--- |
| **SuperPlotsOfData / PlotsOfData / PlotTwist** | Free web/Shiny | Transparent replicate and time-series plots with zero coding. | Single-purpose plotters; no multi-tab recipes, linking, or Python export. |
| **jamovi / JASP** | Free local desktop | Point-and-click t-test/ANOVA/Bayesian stats; jamovi R mode. | Weak messy-file ingestion, no `allotropy`/matrix un-collapsing, no alignment layer. |
| **Orange Data Mining** | Free local desktop | Visual `.ows` workflows replay on new files; `Curve Fit` uses `scipy.curve_fit`. | Node graph is heavy for 2-click lab drops; no unit/join integrity gates. |
| **KNIME** | Free local desktop | Strong batch loops and embedded Python/R nodes. | Steep learning curve; overkill for single-assay bench workflows. |
| **Veusz / LabPlot / MagicPlot** | Free / low-cost desktop | Local curve fitting and publication vector exports; `.vsz` files are Python. | No Schema-on-Read catalog, entity linking, or zero-install browser UI. |
| **OriginPro** | Commercial desktop | Code-free Analysis Templates + drag-and-drop batch processing. | Proprietary, paid, Windows-centric; no Python export. |
| **GraphPad Prism** | Commercial desktop | Benchmark assay stats, 4PL/5PL, survival, and publication figures. | Paid; manual copy/paste; weak multi-machine schema alignment. |
| **Cypher AI (CypherBio)** | Cloud SaaS | Agent-native ELN/LIMS + Python curve fits + reusable assay widgets. | Cloud-hosted (data egress); full ELN/LIMS scope. |
| **`plater` / `Growthcurver` / `CurveCurator` / `SynergyFinder+`** | OSS R / Python | Solve exact plate-reader sub-problems (grid→tidy, kinetics, 4PL QC, synergy). | Disconnected, code-first single-assay packages. |

---

## 4. High-Leverage Technical Decisions & Building Blocks to Keep

| Decision | Applies To | Rationale |
| :--- | :--- | :--- |
| **Evaluate SQLRooms (MIT) or Mosaic (BSD-3) for the browser shell** | `M0` / `M3` | Avoid rebuilding DuckDB-Wasm orchestration, OPFS storage, and cross-filtered dashboard plumbing from scratch. |
| **Borrow Datasette's table/view browser pattern** | `M1` | Lets researchers inspect `raw__*` tables, metadata, and `view__*` organized views transparently. |
| **Borrow Buckaroo's inline histograms + provenance graph + codegen** | `M1` / `M5` | Connects visual cleaning/mapping directly to auditability and one-click standalone Python export. |
| **Adopt DataJoint 2.0's attribute-lineage mental model** | Layer 3 / `M1`–`M3` | Reinforces LabBoard's explicit alignment/link specs and guards against joining unrelated columns that share a name. |
| **Add optional dimensionality checks (Pint or tiny stdlib map) — never auto-convert** | `M1` / `M2` | Distinguish *same-dimension mismatch* (`ms` vs. `s`: offer explicit conversion opt-in later) from *cross-dimension nonsense* (`ms` vs. `mV`: hard block). |
| **Keep `allotropy` (MIT) as Tier 1 native parser, verify ASM schema terms** | `M2` | Reuses Pistoia Alliance/Benchling community parsers instead of writing brittle vendor parsers. |
| **Reimplement plate-grid-to-tidy in Python (no `plater` GPL code)** | `M2` | Preserves permissive licensing while keeping source well coordinates and `0` vs. empty vs. invalid flags. |
| **Borrow `CurveCurator`'s flat-curve / significance check** | `M4` | Prevents blindly reporting bogus `EC50`/`IC50` values on noisy or non-convergent dose-response curves. |
| **Keep JSON catalog descriptors aligned with Frictionless / optional LinkML export** | `M3` / Future | Improves interoperability with FAIR repositories without forcing Schema-on-Write at ingestion. |
| **Use only AG Grid Community (MIT) or `@sqlrooms/data-table` (MIT) for grids** | `M0` / `M1` | Avoids Handsontable and AG Grid Enterprise commercial license fees. |

---

## 5. Open Checks Before `M0` / `M2`

1. **ASM schema redistribution terms:** Confirm attribution/license requirements for any Allotrope Simple Model schema files bundled with `allotropy` in a browser build.
2. **Transitive `npm` license audit (`M0`):** Run an automated license check when initializing the React/TypeScript frontend so no proprietary or GPL package sneaks in via a transitive dependency.
3. **Unit check footprint (`M1`/`M2`):** Benchmark `Pint` bundle size and load time inside Pyodide before choosing it over a small, zero-dependency dimensionality lookup table.
4. **Local SVG-to-PDF export (`M0`/`M5`):** Verify a free, permissive, offline-capable SVG-to-PDF path because Plotly.js static export omits PDF.
