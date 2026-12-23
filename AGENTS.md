# AGENTS.md — LabBoard Repository Router

Use this file to locate LabBoard rules, documentation, development workflow, and verification commands.

## Project Scope

LabBoard provides a local-first **Data-Agnostic Ingestion & Organization Fabric** (`labboard_fabric`) for heterogeneous scientific lab datasets.
It ingests multi-format instrument exports and metadata tables, catalogs their attributes without silent coercion, and builds explicit non-destructive views for downstream visibility dashboards.

## Project Rules

- **Respect the scientific boundary:** Never silently merge attributes across machines, convert units, drop machine-exclusive columns, or invent domain equivalence.
- **Preserve raw data immutably:** Store ingested rows in read-only `raw__<dataset_id>` SQLite tables with SHA-256 hashes, `_lb_dataset_id`, and `_lb_source_row`.
- **Protect cell semantics:** Keep leading-zero IDs (`"0042"`) as `TEXT`, separate numeric `0` from `NULL`, and preserve mixed tokens (`"<LOD"`) with warnings.
- **Guard relational organization:** Gate vertical alignments on unit compatibility and block `M:N` horizontal join fan-out unless explicitly overridden.
- **Quote all SQLite identifiers:** Escape every table and column name with `quote_ident(...)` instead of interpolating raw strings.
- **Keep dependencies lean:** Target Python 3.12+ using stdlib `sqlite3`, `pydantic` v2, `numpy`, and `openpyxl`. Propose new packages only when existing tools fail.
- **Protect lab data and secrets:** Never commit real lab data or credentials. Store synthetic fixtures only under `tests/fixtures/` or `examples/`.
- **Maintain file hygiene:** Use UTF-8 encoding, LF line endings, and a trailing newline on every text file.

## Documentation Map

| Path | Purpose |
| :--- | :--- |
| [README.md](README.md) | Project overview, architecture diagram, `FabricWorkspace` quickstart, and hygiene workflow. |
| [docs/architecture/data-agnostic-fabric.md](docs/architecture/data-agnostic-fabric.md) | Three-layer `labboard_fabric` architecture, data contracts, organization views, and future DuckDB/Pyodide evolution. |
| [docs/architecture/whiteboard-gui.md](docs/architecture/whiteboard-gui.md) | Zero-dependency local HTTP middleware, multipart upload API, monochrome whiteboard/terminal UI, and siloed SVG visibility graphs. |
| [docs/performance/ingestion-benchmarks.md](docs/performance/ingestion-benchmarks.md) | `IngestionMetrics` definitions, before/after benchmark measurements, optimization root causes, and edge-case matrix. |
| [docs/research/heterogeneous-data-fabric.md](docs/research/heterogeneous-data-fabric.md) | Multi-machine dataset analysis, scientific boundary, standards synthesis (BIDS, Frictionless, Schema-on-Read), and runtime stack evaluation. |
| [docs/research/alternatives-and-licensing.md](docs/research/alternatives-and-licensing.md) | Alternative tools comparison, free/open-source license matrix (and traps to avoid), and high-leverage technical decisions for `M0`–`M5`. |
| [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) | Milestone breakdown (`M0`–`M6`), acceptance criteria, and browser feasibility checks. |
| [pre-plan.txt](pre-plan.txt) | Product exploration, user segments, and early feasibility notes. |
| [ideas.txt](ideas.txt) | Original multi-stage analysis and group-tab visibility concepts. |

## Repository Layout

| Path | Purpose |
| :--- | :--- |
| `src/labboard_fabric/` | Core ingestion, SQLite catalog, profiling, alignment, entity linking, benchmarks, local HTTP middleware, static monochrome GUI, and `FabricWorkspace` API. |
| `tests/` | Automated unit, integration, ingestion performance/edge-case, GUI middleware, and repository hygiene tests. |
| `tests/fixtures/` | Deterministic synthetic multi-machine fixtures (`CSV`, `TSV`, `JSON`, sidecars, `XLSX`). |
| `scripts/benchmark_ingestion.py` | Repeatable multi-format ingestion benchmark CLI. |
| `scripts/hygiene/` | Secrets, file, lint, test, and dependency vulnerability check scripts. |

## Development Cycle

1. Read this file and the relevant doc under `docs/architecture/` or `docs/research/` before changing behavior.
2. Create a feature branch from `main` for each feature.
3. Break work into small tasks and make one focused commit per task.
4. Evolve tests in `tests/` and update matching docs alongside code changes.
5. Run all verification commands below and confirm exit code `0` before merging.
6. Merge verified feature branches into `main` cleanly. Push to `origin` only when explicitly requested.

## Check Commands

Activate local Git hooks once per clone:

```bash
./scripts/setup-hooks.sh
```

Run these exact verification commands before merging:

```bash
bash scripts/hygiene/run-all.sh --all
pytest -q
ruff check scripts/ src/ tests/
ruff format --check scripts/ src/ tests/
```

Run staged checks (mirroring `pre-commit`) during development:

```bash
bash scripts/hygiene/run-all.sh --staged
```
