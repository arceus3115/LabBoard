# LabBoard

**Local-first, data-agnostic ingestion, organization, and visibility for heterogeneous scientific datasets.**

LabBoard bridges heterogeneous laboratory exports (`CSV`, `TSV`, `XLSX`/`XLSM`, `JSON`/`JSONL`, gzipped streams `.gz`, and BIDS-style JSON sidecars) and repeatable visibility dashboards without silent data mutations or cloud data egress.
Its core Python package, **`labboard_fabric`**, stores raw exports immutably in SQLite, profiles every attribute with NumPy, suggests candidate relationships, builds researcher-approved non-destructive SQL views, and ships a zero-dependency local **Whiteboard / Dark Visibility GUI** with a monochrome structural base, primary-color visual aids, and Align/Link graphical diagnostics.

---

## Core Principles

- **Strict Scientific Boundary:** LabBoard never silently merges attributes across instruments, converts units, drops machine-exclusive columns, or invents domain equivalence. It catalogs raw files, surfaces candidate relationships with transparent rationale, and requires explicit specs before organizing data.
- **Zero Silent Mutations:** Leading-zero identifiers (`"0042"`) remain `TEXT`, numeric `0` stays distinct from `NULL`, mixed tokens (`"<LOD"`) remain preserved with `coercion_warnings`, and unit conflicts raise `UnitConflictError`.
- **Non-Destructive Organization:** Layer 1 `raw__<dataset_id>` tables stay immutable with SHA-256 hashes and `_lb_source_row` provenance. Vertical alignments (`UNION ALL`) and horizontal entity links (`LEFT`/`INNER JOIN`) run as non-destructive SQL views with `M:N` fan-out protection (`LinkIntegrityError`).
- **Local-First Privacy (Zero Data Egress):** All ingestion, profiling, storage, and view queries execute strictly locally on Python 3.12+ (`sqlite3`, `numpy`, `pydantic` v2, `openpyxl`), designed for seamless Pyodide browser portability and future DuckDB/DuckDB-Wasm scaling.

---

## Architecture Overview

```mermaid
flowchart LR
    Files["Heterogeneous Lab Files\n(CSV / TSV / XLSX / JSON + BIDS Sidecars)"] --> L1["Layer 1: Immutable Ingestion\n(SHA-256, _lb_source_row, cell-safety guards)"]
    L1 --> Raw["Immutable SQLite Tables\n(raw__{dataset_id})"]
    Raw --> L2["Layer 2: Schema-on-Read Catalog\n(FabricCatalog + NumPy Profiler + DashboardRole)"]
    L2 --> Suggest["Advisory Suggestions\n(Alignment & Entity Link Candidates)"]
    Suggest -. "Researcher approves spec" .-> L3
    L2 --> L3["Layer 3: Non-Destructive Views\n(AlignmentSpec UNION ALL | EntityLinkSpec JOIN)"]
    L3 --> Desc["OrganizedViewDescriptor\n(Uniform Dashboard-Readiness Contract)"]
    Desc --> Dash["Downstream Visibility & Analytics\n(Home Views, Group Tabs, Stages 1-4+ / Pyodide)"]
```

---

## Documentation Index

| Document | Purpose |
| :--- | :--- |
| [AGENTS.md](AGENTS.md) | Concise repository router covering project rules, documentation map, development cycle, and exact check commands. |
| [Data-Agnostic Fabric Architecture](docs/architecture/data-agnostic-fabric.md) | Three-layer `labboard_fabric` design: immutable ingestion, Schema-on-Read SQLite catalog, vertical/horizontal organization views, `OrganizedViewDescriptor`, and browser evolution. |
| [Whiteboard & Terminal GUI Architecture](docs/architecture/whiteboard-gui.md) | Zero-dependency local HTTP middleware, multipart upload API, monochrome whiteboard/terminal design system, and siloed SVG site visibility graphs. |
| [Ingestion Performance Benchmarks](docs/performance/ingestion-benchmarks.md) | `IngestionMetrics` definitions, before/after `10,000 × 25` CSV optimization results, multi-format suite measurements, and edge-case hardening matrix. |
| [Heterogeneous Data Fabric Research](docs/research/heterogeneous-data-fabric.md) | Multi-machine dataset analysis, scientific boundary, standards synthesis (BIDS, Frictionless, Schema-on-Read), and Python vs. Go vs. Rust runtime evaluation. |
| [Alternatives & Licensing Research](docs/research/alternatives-and-licensing.md) | Alternative tools comparison, free/open-source license matrix (and traps to avoid), and high-leverage technical decisions for `M0`–`M5`. |
| [Implementation Plan](IMPLEMENTATION_PLAN.md) | Milestone breakdown (`M0`–`M6`), acceptance tests, browser feasibility checks, and pilot release gates. |
| [Product & Market Exploration](pre-plan.txt) | Problem analysis, target user groups, competitive landscape, and product strategy notes. |
| [Core Workflow Notes](ideas.txt) | Original concept notes covering multi-stage processing and named group-tab visibility. |

---

## Installation

Install `labboard-fabric` in editable mode from the repository root (requires Python 3.12+):

```bash
pip install -e .
```

Or run scripts and examples directly with `PYTHONPATH=src` without installing.

---

## Local Visibility GUI (Whiteboard / Dark)

Launch the zero-dependency local HTTP middleware and visibility whiteboard directly from the repository root:

```bash
# Run directly without installing (preloads synthetic multi-site demo study)
PYTHONPATH=src python3 -m labboard_fabric --port 8765 --load-demo --open-browser

# Or use the console script after `pip install -e .`
labboard-ui --port 8765 --load-demo --open-browser

# Persist the catalog to a local SQLite database file
PYTHONPATH=src python3 -m labboard_fabric --db local-data/study.sqlite
```

Key capabilities:
- **Multi-format drag-and-drop upload with blocking progress modal:** `.csv`, `.tsv`, `.tab`, `.xlsx`, `.xlsm`, `.json`, `.jsonl`, `.ndjson`, and `.gz` (`64 MiB` upload cap, automatic BIDS stem + `*_sidecar.json` pairing, and a top-layer native `<dialog>` + `<progress>` modal that prevents mid-load interaction and skips intermediate suggestion recomputation).
- **Monochrome structural base + primary-color visual aids:** Pure grayscale `--bw-*` structural chrome across **Whiteboard (Light)** and **Dark** themes (`prefers-color-scheme`, `light-dark()`, Forced Colors Mode, zero network egress `connect-src 'self'`), paired with color-plus-shape primary-color data tokens (`● □ △ ◇ + ×`, dashed patterns, and explicit text badges).
- **Vectorized NumPy visibility engine (`66 ms` on `10,000 × 25`):** Computes full-dataset Pearson `r`, tie-adjusted Spearman `ρ`, OLS slopes, grouped `η²`, and histograms (`24×` faster than row-by-row Python loops) with cached `/api/workspace` suggestions (`1.2 ms`).
- **Pure-NumPy statistical modeling & full-dataset `/model` analytics (`stats_models.py`):** Zero new runtime dependencies. Supports AIC-ranked trend models (`OLS` + hatched `95% CI`, `Theil–Sen`, `Quadratic`/`Cubic`, `Log-Linear`, `Power Law`, `Exponential`, `LOWESS`, Levenberg–Marquardt `4PL` dose-response with `[EC50]` target & convergence gating), `Residuals vs. Fitted` (Breusch–Pagan heteroscedasticity check), `2D Density Grid`, group inference (`Welch t`, `Mann–Whitney U`, `One-way`/`Welch ANOVA`, `Kruskal–Wallis H`, Holm–Bonferroni post-hoc contrasts, `95% CI`/`SD`/`SEM`/Silverman KDE `Violin + IQR Box`), temporal `95% CI` & `Δy/Δt`, categorical `2D Residual Heatmap`, standardized `2D PCA Biplot`, and exact `Kaplan–Meier / ECDF` step curves with Greenwood `95% CI`.
- **Siloed visibility, `[00] DASHBOARD`, & Align/Link graphical diagnostics:** **`[00] DASHBOARD`** (user-driven tab persisting up to `4` SQLite-backed modules packaged from `[A]` Pairwise Association — with its inference notes strip, SVG graph, accessible summary/post-hoc tables, and editable notes — or `[B]` Attribute Distribution with 0/NULL integrity counters, graph, and summary table), **[A] Pairwise Association & Modeling Graph** (full-dataset on-demand modeling, inline inference strip, aligned per-source trends / ANCOVA / `[SIMPSON !]`, linked `Cross-Link Only` filter & `[PSEUDOREPLICATION 1:N]` guards), **[R] Relational Diagnostics** (SuperPlot source lanes, bipartite link match/fan-out bar, and fan-out-collapsed Attrition Bias inspector), **[B] Distribution & 0 / NULL Integrity** (`Histogram` vs. `ECDF / Kaplan–Meier` + skewness/kurtosis/Jarque–Bera + accessible summary table), **[C] Completeness & Cross-File Associations**, and **[03] ALIGN & LINK** (Entity Overlap UpSet Matrix, Schema Alignment Matrix, and Link Accounting preview enforcing `UnitConflictError` and `M:N` `LinkIntegrityError` guards).

---

## Ingestion Benchmarks

Run the repeatable deterministic benchmark suite across 5 synthetic workloads (`csv_10k_mixed`, `tsv_gz_5k`, `xlsx_5k_multisheet`, `json_5k_nested`, `jsonl_10k_stream`):

```bash
PYTHONPATH=src python3 scripts/benchmark_ingestion.py --repeats 3
```

See [Ingestion Performance Benchmarks](docs/performance/ingestion-benchmarks.md) for full `IngestionMetrics` definitions, before/after results (`10,000 × 25` CSV: **`229.5 ms`**, **7.3× faster**, **`54` SQLite queries**, **`28.58 MiB` peak heap**), and the edge-case hardening matrix.

---

## Quickstart (`FabricWorkspace`)

Use `FabricWorkspace` to ingest multi-machine datasets, inspect cataloged attributes, align compatible concepts vertically, link cohort metadata horizontally, and read uniform dashboard descriptors:

```python
from labboard_fabric import (
    AlignmentSpec,
    AttributeAlignmentItem,
    EntityLinkSpec,
    FabricWorkspace,
)

with FabricWorkspace(":memory:") as ws:
    # 1. Ingest heterogeneous multi-machine files into immutable raw SQLite tables
    (siemens,) = ws.add_dataset("tests/fixtures/siemens_mri.csv", name="siemens_mri")
    (ge,) = ws.add_dataset(
        "tests/fixtures/ge_mri.json",
        name="ge_mri",
        sidecar_path="tests/fixtures/ge_mri_sidecar.json",
    )
    (demographics,) = ws.add_dataset(
        "tests/fixtures/clinical_cohort.xlsx",
        name="clinical_demographics",
    )

    # 2. Review advisory candidate alignments across scanners (read-only suggestions)
    candidates = ws.suggest_attribute_alignments([siemens.dataset_id, ge.dataset_id])

    # 3. Materialize an explicit vertical alignment (UNION ALL; preserves exclusive columns)
    # Note: aligning TR (ms) with acq.tr (s) raises UnitConflictError unless overridden.
    aligned = ws.create_aligned_view(
        AlignmentSpec(
            view_id="all_mri_scans",
            title="Combined 3T MRI Scans (Siemens + GE)",
            dataset_ids=(siemens.dataset_id, ge.dataset_id),
            aligned_attributes=(
                AttributeAlignmentItem(
                    concept_name="subject_id",
                    sources={siemens.dataset_id: "subject_id", ge.dataset_id: "subject_code"},
                ),
                AttributeAlignmentItem(
                    concept_name="hippocampal_volume",
                    sources={
                        siemens.dataset_id: "hippocampus_vol [mm3]",
                        ge.dataset_id: "hippocampal_volume",
                    },
                ),
            ),
            include_unmapped_attributes=True,
        )
    )

    # 4. Link clinical demographics horizontally with cardinality diagnostics & M:N guard
    linked = ws.create_linked_view(
        EntityLinkSpec(
            view_id="mri_with_clinical",
            title="3T MRI Scans + Clinical Demographics",
            left_id=aligned.target_id,
            right_id=demographics.dataset_id,
            left_keys=("subject_id",),
            right_keys=("participant_id",),
            join_type="left",
            normalize_keys=True,
            right_prefix="clinical_",
            allow_many_to_many=False,
        )
    )

    # 5. Inspect uniform dashboard-readiness metadata and query organized rows
    descriptor = ws.describe_for_dashboard(linked.target_id)
    print("Measures:", [attr.column_name for attr in descriptor.measures])
    print("Coverage:", descriptor.attribute_coverage)
    print("Link cardinality:", descriptor.link_diagnostics.cardinality)
    rows = ws.query_rows(linked.target_id, limit=5)
```

---

## Roadmap

| Milestone | Status | Focus | Key Exit Criteria |
| :--- | :--- | :--- | :--- |
| **Core Fabric** | Implemented | `labboard_fabric` (Layers 1–3) | Multi-format ingestion (`CSV`/`TSV`/`XLSX`/`XLSM`/`JSON`/`JSONL`/`.gz` + BIDS sidecars), SQLite + NumPy catalog, vertical alignments, horizontal entity links, and uniform `OrganizedViewDescriptor`. |
| **Ingestion Perf & Hardening** | Implemented | `IngestionMetrics` & Benchmarks | `7.3×` faster `10k × 25` CSV ingestion, batched profiling (`54` queries), `ingest_bytes`, UTF-16/Windows-1252 fallback, 64-bit integer overflow guard, and atomic rollback. |
| **Local Visibility GUI** | Implemented | Middleware, Vectorized Analytics & UI | Zero-dependency stdlib HTTP middleware (`127.0.0.1`), vectorized NumPy `/visibility` (`66 ms` on `10k × 25`), blocking `<dialog>`/`<progress>` upload modal, monochrome Whiteboard/Dark chrome with primary-color visual aids, and Align/Link graphical diagnostics (UpSet, Schema Matrix, Bipartite Link, SuperPlot, Simpson's paradox, Attrition Bias). |
| **M0** | Planned | Browser Feasibility | Offline run with zero network egress, DuckDB-Wasm ↔ Pyodide Arrow handoff, `allotropy` and export benchmarks. |
| **M1** | Planned | Repeat Workflow | Two-click mapping preview, Home + Group Tabs, recipe save/replay, strict unit-conflict gating. |
| **M2** | Planned | Expanded Ingestion | Tier 1 native ASM (`allotropy`), Tier 2 messy spreadsheet & 96/384-well matrix un-collapsing, Tier 3 replay contract. |
| **M3** | Planned | Dashboards & Recipes | 3–5 ranked Home views, versioned data-free JSON Recipe schema, multi-layout replay verification. |
| **M4** | Planned | Validated Analyses | Error bars (SD/SEM/95% CI), assumption-checked t-test/ANOVA, OLS regression, 4PL/5PL dose-response, Kaplan–Meier. |
| **M5** | Planned | Reproducibility & Exports | One-click Python script export verified against browser outputs; `SVG`, `PDF`, and `300-DPI PNG` verification. |
| **M6** | Planned | Domain Pilot & Release | 15 bench scientists in one pilot domain; zero silent errors or data egress before release. |

---

## Repository Structure

```text
LabBoard/
├── .github/workflows/ci.yml                 # CI mirror of local hygiene, tests, and strict vuln audit
├── .githooks/                               # Version-controlled Git pre-commit & pre-push hooks
├── AGENTS.md                                # Repository router, rules, and verification commands
├── docs/
│   ├── architecture/
│   │   ├── data-agnostic-fabric.md          # 3-layer labboard_fabric architecture & future evolution
│   │   └── whiteboard-gui.md                # Local middleware API, monochrome UI, & visibility graphs
│   ├── performance/
│   │   └── ingestion-benchmarks.md          # IngestionMetrics, before/after results, & edge cases
│   └── research/
│       ├── alternatives-and-licensing.md    # Alternative tools comparison & OSS license matrix
│       └── heterogeneous-data-fabric.md     # Multi-machine heterogeneity, standards, & stack evaluation
├── src/
│   └── labboard_fabric/                     # Core Python package
│       ├── __init__.py                      # Public package exports
│       ├── __main__.py                      # CLI entrypoint (`python3 -m labboard_fabric` / `labboard-ui`)
│       ├── benchmarks.py                    # Deterministic multi-format benchmark workloads
│       ├── catalog.py                       # SQLite catalog, raw tables, batched profiling, & telemetry
│       ├── exceptions.py                    # Domain-specific errors (UnitConflictError, LinkIntegrityError)
│       ├── ingest.py                        # Multi-format, gzip, & BIDS sidecar ingestion
│       ├── models.py                        # Pydantic v2 specs, profiles, metrics, & descriptors
│       ├── organize.py                      # Alignment, entity linking, UpSet overlap, & descriptors
│       ├── server.py                        # Local stdlib HTTP middleware, /model, & cached workspace API
│       ├── stats_models.py                  # Pure-NumPy statistical modeling, inference, KM/ECDF, & PCA
│       ├── visibility_api.py                # Visibility & /model payloads, alignment & linkage diagnostics
│       ├── visibility_engine.py             # Vectorized NumPy correlation, OLS, eta², & histograms
│       ├── static/                          # Whiteboard/Dark HTML, CSS, & JS with primary-color aids
│       └── workspace.py                     # High-level FabricWorkspace facade
├── scripts/
│   ├── benchmark_ingestion.py               # Repeatable ingestion benchmark CLI
│   ├── setup-hooks.sh                       # One-time local Git hook activation & toolchain check
│   └── hygiene/                             # Modular secrets, file, lint, test, and vuln checkers
├── tests/
│   └── fixtures/                            # Deterministic synthetic multi-machine test fixtures
├── IMPLEMENTATION_PLAN.md                   # M0–M6 engineering milestones & acceptance criteria
├── pre-plan.txt                             # Product strategy & feasibility notes
├── ideas.txt                                # Initial concept notes
├── pyproject.toml                           # Package manifest and pytest configuration
└── ruff.toml                                # Python lint & formatting rules
```

---

## Development, Testing & Codebase Hygiene

### Prerequisites

- **Git**
- **Python 3.12+** with `pydantic>=2.0`, `numpy>=2.0`, `openpyxl>=3.1`, `pytest`, and `ruff` (optional: `uv`, `pip-audit`, `gitleaks`)
- **Node.js 22+** and `npm` (for future browser UI milestones)

### 1. Activate Git Hooks (One-Time Setup)

After cloning the repository, activate the version-controlled Git hooks:

```bash
./scripts/setup-hooks.sh
```

This configures `git config core.hooksPath .githooks` and verifies your local toolchain.

### 2. What the Hooks Enforce

| Hook | Scope | Checks Executed |
| :--- | :--- | :--- |
| **`pre-commit`** | Staged files | Secrets scanning on exact staged blobs (`check-secrets.sh` / `check-secrets.py` + optional `gitleaks`), file/syntax/raw-lab-data guardrails (`check-files.py`), shell + Python (`ruff`) + JS/TS lint/format checks (`check-lint.sh`), automated tests (`check-tests.sh`), and dependency vulnerability scans (`check-vulns.sh`). |
| **`pre-push`** | Full repository | Full-repo run of secrets protection, file hygiene, linting, formatting, tests, and dependency vulnerability audits. |
| **GitHub Actions CI** | Every push & PR to `main` | Runs Gitleaks plus `scripts/hygiene/run-all.sh --all --strict`. |

### 3. Running Checks & Tests Manually

```bash
# Run full repository hygiene suite (same as pre-push)
bash scripts/hygiene/run-all.sh --all

# Run hygiene checks on staged files only (same as pre-commit)
bash scripts/hygiene/run-all.sh --staged

# Run full checks with strict vulnerability enforcement (same as CI)
bash scripts/hygiene/run-all.sh --all --strict

# Run Python tests, lint, and formatting checks directly
pytest -q
ruff check scripts/ src/ tests/
ruff format --check scripts/ src/ tests/
```

### Secrets & Lab-Data Privacy Guardrails

- **Dedicated Secrets Protection (`check-secrets.sh` / `check-secrets.py`):** Scans exact staged Git blobs (`git show :<path>`), blocking `.env*`, private keys, service-account credentials, provider tokens, connection URIs with passwords, and high-entropy assignments while redacting findings in output.
- **Lab Data Guardrail (`check-files.py`):** Blocks committing binary/spreadsheet lab formats (`.xlsx`, `.xls`, `.parquet`, `.fcs`, `.raw`) outside `tests/fixtures/` and `examples/`, and ignores `local-data/` in `.gitignore`.

---

## License

TBD — license will be finalized prior to public release.
