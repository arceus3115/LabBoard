# LabBoard

**Drop-in assay visibility for any lab, any dataset — 100% local in your browser.**

LabBoard bridges raw scientific instrument exports (`CSV`, `TSV`, `XLSX`, and vendor plate-reader/assay dumps) and repeatable, publication-grade visual dashboards without requiring desktop licenses, Python environment setup, or uploading unpublished data to a cloud server.

---

## Core Principles

- **Local-First Privacy (Zero Data Egress):** All parsing, profiling, statistical computation, and plotting run inside the browser via **DuckDB-Wasm** and **Pyodide** (NumPy, SciPy, Pandas). No filenames, headers, raw measurements, or computed results leave the user's device.
- **Data-Agnostic Fabric Processing:** A 3-tier ingestion pipeline (native Allotrope Simple Model parsing via `allotropy`, heuristic tabular/matrix sniffing, and deterministic recipe replay) normalizes heterogeneous lab files into a single typed, unit-aware, provenance-preserving **Canonical Assay Table (CAT)**.
- **No Silent Mutations:** Ambiguous headers, variable roles, or unit mismatches (e.g., `Signal (AU)` vs. `Signal (mV)`) halt automatic replacement and prompt explicit review rather than silently coercing or relabeling values.
- **Repeatable Boards & Peer-Review Reproducibility:** Every configured dashboard saves as a lightweight, data-free **JSON Board Recipe** for instant replay on the next plate or batch, and exports as a clean, standalone **Python script** plus publication-ready figures (`SVG`, `300-DPI PNG`, and `PDF`).

---

## How LabBoard Works

```mermaid
flowchart LR
    File["Raw Lab File\n(CSV / TSV / XLSX / Instrument Export)"] --> Fabric["Data-Agnostic Fabric\n(Tier 1: Allotropy | Tier 2: Sniffer | Tier 3: Recipe Replay)"]
    Fabric --> CAT["Canonical Assay Table (Arrow IPC)\n+ SchemaGraph & Unit Registry"]
    CAT --> DuckDB["DuckDB-Wasm Worker\n(Profiling & Aggregations)"]
    CAT --> Pyodide["Pyodide Worker\n(SciPy / NumPy / Pandas)"]
    DuckDB --> Stages["Multi-Stage Analysis Engine\nStage 1: Direct Views\nStage 2: Summaries & Stats\nStage 3+: Curves, Survival & Models"]
    Pyodide --> Stages
    Stages --> UI["Home Dashboard & Named Group Tabs\n(Plotly Interactive Views)"]
    UI --> Export["Outputs\nJSON Recipe | Python Script | SVG / 300-DPI PNG / PDF"]
```

### Core User Workflow

1. **Drop Data:** Drag a `CSV`, `TSV`, `XLSX`, or supported instrument file into the browser.
2. **Confirm Mapping (<= 2 clicks):** Preview original headers, detected units, and suggested independent/dependent/replicate roles.
3. **Explore Home & Group Tabs:** Home populates with 3–5 eligible views ranked for the confirmed data layout (e.g., plate heatmaps, grouped bar + scatter, strip/box/violin, time series). Create custom **Group Tabs** to pin specific plots and visibility metrics independently of experimental groups in the file.
4. **Apply Multi-Stage Analyses:** Layer statistical summaries, assumption-checked hypothesis tests, linear regressions, dose-response (4PL/5PL), and survival curves with isolated failure handling.
5. **Save Recipe & Replay:** Persist the board structure as a JSON recipe (excluding raw rows). Drop next week's plate export and refresh Home and all Group Tabs automatically.
6. **Export:** Download publication-ready graphics (`SVG`, `300-DPI PNG`, `PDF`) or a reproducible Python script reproducing the exact transforms and statistics offline.

---

## Documentation Index

| Document | Purpose |
| :--- | :--- |
| [Data-Agnostic Fabric System Design](docs/DATA_AGNOSTIC_FABRIC_DESIGN.md) | Deep-dive architecture for canonical data modeling, 3-tier ingestion, Arrow IPC runtime handoff, multi-stage statistical fabric, recipe contracts, and reproducibility guarantees. |
| [Implementation Plan](IMPLEMENTATION_PLAN.md) | Milestone breakdown (`M0`–`M6`), acceptance tests, browser feasibility checks, and pilot release gates. |
| [Product & Market Exploration](pre-plan.txt) | Problem analysis, target user groups, competitive landscape, and technology selection rationale. |
| [Core Workflow Notes](ideas.txt) | Original concept notes covering multi-stage processing and group tab visibility. |

---

## Roadmap

| Milestone | Focus | Key Exit Criteria |
| :--- | :--- | :--- |
| **M0** | Browser Feasibility | Offline CSV run with zero network egress, DuckDB-Wasm ↔ Pyodide Arrow handoff, `allotropy` & export feasibility benchmarks. |
| **M1** | Repeat Workflow | 2-click mapping preview, Home + Group Tabs, recipe save/replay, strict unit-conflict gating. |
| **M2** | Expanded Ingestion | Tier 1 native ASM (`allotropy`), Tier 2 messy CSV/TSV/XLSX & 96/384-well matrix sniffer, Tier 3 replay contract. |
| **M3** | Dashboards & Recipes | 3–5 ranked Home views, full versioned JSON Recipe schema, multi-layout replay verification. |
| **M4** | Validated Analyses | Error bars (SD/SEM/95% CI), t-test/ANOVA with assumption checks, linear regression, 4PL/5PL dose-response, Kaplan–Meier. |
| **M5** | Reproducibility & Exports | One-click Python script export verified against browser outputs; `SVG`, `PDF`, and `300-DPI PNG` verification. |
| **M6** | Domain Pilot & Release | 15 bench scientists in one pilot domain (plate-reader exports); zero silent errors or data egress before release. |

---

## Repository Structure

```text
LabBoard/
├── .github/workflows/ci.yml            # CI mirror of local hygiene, tests, and strict vuln audit
├── .githooks/                          # Version-controlled Git pre-commit & pre-push hooks
├── docs/
│   └── DATA_AGNOSTIC_FABRIC_DESIGN.md  # System design for data-agnostic fabric processing
├── scripts/
│   ├── setup-hooks.sh                  # One-time local Git hook activation & toolchain check
│   └── hygiene/                        # Modular file, lint, test, and vulnerability checkers
├── tests/                              # Automated test suite
├── IMPLEMENTATION_PLAN.md              # M0–M6 engineering milestones & acceptance criteria
├── pre-plan.txt                        # Product strategy & feasibility notes
├── ideas.txt                           # Initial concept notes
└── ruff.toml                           # Python lint & formatting rules
```

---

## Development & Codebase Hygiene

### Prerequisites

- **Git**
- **Python 3.12+** with `ruff` and `pytest` (optional: `uv`, `pip-audit`)
- **Node.js 22+** and `npm` (used as the React/TypeScript frontend is scaffolded in M0)

### 1. Activate Git Hooks (One-Time Setup)

After cloning the repository, activate the version-controlled Git hooks:

```bash
./scripts/setup-hooks.sh
```

This configures `git config core.hooksPath .githooks` and verifies your local toolchain.

### 2. What the Hooks Enforce

| Hook | Scope | Checks Executed |
| :--- | :--- | :--- |
| **`pre-commit`** | Staged files | Dedicated secrets protection scanning exact staged Git blobs (`check-secrets.sh` / `check-secrets.py` + optional `gitleaks` via `.gitleaks.toml`), file/syntax/raw-lab-data guardrails (`check-files.py`), shell + Python (`ruff`) + JS/TS (`eslint`/`tsc`) lint & format checks (`check-lint.sh`), automated tests (`check-tests.sh`), and dependency vulnerability scans when manifests change (`check-vulns.sh`). |
| **`pre-push`** | Full repository | Full-repo run of secrets protection, file hygiene, linting, formatting, test suites, and dependency vulnerability audits (`npm audit --audit-level=high`, `pip-audit`). |
| **GitHub Actions CI** | Every push & PR to `main` | Runs Gitleaks plus `scripts/hygiene/run-all.sh --all --strict` (strict mode fails if vulnerability registries cannot be queried). |

### 3. Running Checks Manually

```bash
# Run checks on staged files only (same as pre-commit)
bash scripts/hygiene/run-all.sh --staged

# Run checks across the entire repository (same as pre-push)
bash scripts/hygiene/run-all.sh --all

# Run full checks with strict vulnerability enforcement (same as CI)
bash scripts/hygiene/run-all.sh --all --strict
```

### Secrets & Lab-Data Privacy Guardrails in Git

- **Dedicated Secrets Protection (`check-secrets.sh` / `check-secrets.py`):** Runs first on every commit against exact staged Git blobs (`git show :<path>`), blocking `.env*`/private-key/service-account files, provider tokens (AWS, GitHub, OpenAI, Anthropic, Google, Slack, Stripe, PyPI, npm, Hugging Face, JWTs, DB URIs with passwords), and high-entropy secret assignments while redacting findings in output. Install optional [`gitleaks`](https://github.com/gitleaks/gitleaks) (`brew install gitleaks`) to automatically layer Gitleaks (`.gitleaks.toml`) on top.
- **Lab Data Guardrail (`check-files.py`):** Blocks committing raw binary/spreadsheet data formats (`.xlsx`, `.xls`, `.parquet`, `.fcs`, `.raw`) outside `tests/fixtures/` and `examples/`, and ignores `local-data/` in `.gitignore`.

---

## License

TBD — license will be finalized prior to public release.
