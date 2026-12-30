"""Schema-on-Read SQLite catalog and NumPy-backed attribute profiler for LabBoard."""

from __future__ import annotations

import datetime as dt
import re
import sqlite3
import time
import tracemalloc
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import numpy as np

from labboard_fabric.exceptions import CatalogNotFoundError, IngestionError
from labboard_fabric.ingest import (
    MAX_DECOMPRESSED_BYTES,
    ParsedDataset,
    SQLiteType,
    _ingest_bytes_with_timings,
    _parse_finite_float,
    extract_header_unit,
)
from labboard_fabric.models import (
    AttributeProfile,
    DashboardModuleRecord,
    DashboardRole,
    DatasetRecord,
    IngestionMetrics,
    LogicalType,
    NumericSummary,
    OrganizedViewDescriptor,
    SourceFormat,
    UnitHint,
    ValueFrequency,
)

_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9_]+")
_ID_EXACT_NAMES = frozenset(
    {
        "id",
        "uid",
        "uuid",
        "key",
        "code",
        "subject",
        "participant",
        "patient",
        "sample",
        "specimen",
        "barcode",
        "well",
        "run",
        "session",
        "record",
    }
)
_ID_SUFFIXES = (
    "_id",
    "_uid",
    "_uuid",
    "_key",
    "_code",
    "_barcode",
    "_no",
    "_num",
)
_CAMEL_ID_SUFFIXES = ("ID", "Id", "UID", "Uid", "UUID", "Code", "Key")
_ID_PREFIXES = (
    "id_",
    "subject_id",
    "participant_id",
    "patient_id",
    "sample_id",
    "specimen_id",
    "record_id",
)
_COMPACT_CODE_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_HEADER_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")
_TEMPORAL_UNITS_LOWER = frozenset(
    {
        "ms",
        "s",
        "min",
        "h",
        "years",
        "year",
        "yr",
        "yrs",
        "d",
        "day",
        "days",
        "wk",
        "week",
        "weeks",
        "mo",
        "month",
        "months",
        "us",
        "ns",
    }
)
_TEMPORAL_YEAR_TOKENS = frozenset({"year", "yr"})
_TEMPORAL_CORE_TOKENS = frozenset(
    {
        "time",
        "timepoint",
        "timepoints",
        "timestep",
        "timesteps",
        "elapsed",
        "duration",
        "timestamp",
        "followup",
        "epoch",
    }
)
_TEMPORAL_STEP_TOKENS = frozenset(
    {
        "day",
        "days",
        "week",
        "weeks",
        "month",
        "months",
        "hour",
        "hours",
        "minute",
        "minutes",
        "second",
        "seconds",
        "step",
        "steps",
    }
)
_TEMPORAL_SHORT_AXIS_TOKENS = frozenset({"t", "dt"})
_TEMPORAL_UNIT_QUALIFIED_TOKENS = frozenset({"incubation", "retention", "latency", "interval"})
_TEMPORAL_UNIT_NAME_TOKENS = frozenset(
    {
        "ms",
        "msec",
        "s",
        "sec",
        "secs",
        "min",
        "mins",
        "h",
        "hr",
        "hrs",
        "d",
        "day",
        "days",
        "wk",
        "week",
        "weeks",
        "mo",
        "month",
        "months",
        "yr",
        "yrs",
        "year",
        "years",
    }
)
_CENSORED_EXACT_TOKENS = frozenset(
    {"nd", "n.d.", "lod", "loq", "bloq", "uloq", "bdl", "adl", "bql"}
)
_CENSORED_PREFIX_RE = re.compile(r"^[<>]=?\s*(?:\d|\.|lod|loq|uloq|bloq|dl)", re.IGNORECASE)
_VALID_SQLITE_TYPES = frozenset({"INTEGER", "REAL", "TEXT"})
_BATCH_PROFILE_CHUNK = 64


def quote_ident(name: str) -> str:
    """Safely double-quote a SQLite identifier, escaping embedded double quotes."""
    if not name or "\x00" in name:
        raise ValueError(f"Invalid SQLite identifier: {name!r}")
    return '"' + name.replace('"', '""') + '"'


def _slugify_dataset_name(name: str) -> str:
    slug = _SLUG_NON_ALNUM_RE.sub("_", name.strip().lower()).strip("_")
    if not slug:
        slug = "dataset"
    if slug[0].isdigit():
        slug = f"ds_{slug}"
    return slug


def _is_identifier_name(column_name: str, original_name: str) -> bool:
    for raw in (column_name, original_name):
        stripped = raw.strip()
        if stripped.endswith(_CAMEL_ID_SUFFIXES):
            return True
        norm = _SLUG_NON_ALNUM_RE.sub("_", stripped.lower()).strip("_")
        if not norm:
            continue
        if norm in _ID_EXACT_NAMES:
            return True
        if norm.startswith(_ID_PREFIXES):
            return True
        if norm.endswith(_ID_SUFFIXES):
            return True
    return False


def _coerce_unit_hint(raw: Any) -> UnitHint:
    if raw is None:
        return UnitHint(source="none")
    if isinstance(raw, UnitHint):
        return raw
    if isinstance(raw, dict):
        return UnitHint.model_validate(raw)
    raise TypeError(f"Unsupported unit_hint value: {type(raw).__name__}")


def _assign_dashboard_role(
    logical_type: LogicalType,
    is_candidate_key: bool,
    role_override: DashboardRole | None,
) -> DashboardRole:
    if role_override is not None:
        return role_override
    if logical_type == "identifier" or is_candidate_key:
        return "identifier"
    if logical_type == "temporal":
        return "temporal"
    if logical_type in ("integer", "float"):
        return "measure"
    if logical_type in ("categorical", "boolean"):
        return "dimension"
    return "metadata"


def _summarize_finite_array(finite: np.ndarray) -> NumericSummary:
    p25, median, p75 = np.percentile(finite, (25.0, 50.0, 75.0))
    return NumericSummary(
        min=float(np.min(finite)),
        p25=float(p25),
        median=float(median),
        mean=float(np.mean(finite)),
        p75=float(p75),
        max=float(np.max(finite)),
        stddev=float(np.std(finite, ddof=1)) if finite.size >= 2 else 0.0,
    )


def _looks_like_censored_token(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return False
    if stripped.lower() in _CENSORED_EXACT_TOKENS:
        return True
    return bool(_CENSORED_PREFIX_RE.match(stripped))


def _tokenize_header_base(original_name: str, column_name: str) -> list[str]:
    base_name, _ = extract_header_unit(original_name)
    split_camel = _CAMEL_SPLIT_RE.sub(" ", base_name)
    tokens = [tok for tok in _HEADER_TOKEN_SPLIT_RE.split(split_camel.lower()) if tok]
    if not tokens:
        split_col = _CAMEL_SPLIT_RE.sub(" ", column_name)
        tokens = [tok for tok in _HEADER_TOKEN_SPLIT_RE.split(split_col.lower()) if tok]
    return tokens


def _is_temporal_axis(
    column_name: str,
    original_name: str,
    logical_type: LogicalType,
    role: DashboardRole,
    unit_hint: UnitHint,
    numeric_summary: NumericSummary | None,
) -> bool:
    if logical_type == "temporal" or role == "temporal":
        return True
    if logical_type not in ("integer", "float") or numeric_summary is None:
        return False

    norm_unit_lower = unit_hint.normalized_unit.lower() if unit_hint.normalized_unit else None
    has_temporal_unit = norm_unit_lower in _TEMPORAL_UNITS_LOWER
    if norm_unit_lower is not None and not has_temporal_unit:
        return False

    tokens = _tokenize_header_base(original_name, column_name)
    if not tokens:
        return False
    token_set = set(tokens)

    # Demographic age (e.g. age_years, age (years)) is not a longitudinal time axis.
    if "age" in token_set:
        return False

    # Calendar years (e.g. gapminder.year 1952..2007, penguins.year 2007..2009).
    if (token_set & _TEMPORAL_YEAR_TOKENS) and (
        1800.0 <= numeric_summary.min and numeric_summary.max <= 2200.0
    ):
        return True

    # Explicit temporal/elapsed header tokens (time, timepoint, elapsed, duration, follow_up).
    if (token_set & _TEMPORAL_CORE_TOKENS) or {"follow", "up"}.issubset(token_set):
        return True

    # Explicit step/calendar-unit header tokens (day, week, month, hour, minute, second, step).
    if token_set & _TEMPORAL_STEP_TOKENS:
        return True

    # Short time symbols (t, dt) only when paired with a temporal unit.
    if (token_set & _TEMPORAL_SHORT_AXIS_TOKENS) and (
        has_temporal_unit or bool(token_set & _TEMPORAL_UNIT_NAME_TOKENS)
    ):
        return True

    # Assay/kinetic interval nouns when explicitly tagged with a temporal unit.
    if has_temporal_unit and (token_set & _TEMPORAL_UNIT_QUALIFIED_TOKENS):
        return True

    return False


class FabricCatalog:
    """SQLite-backed Schema-on-Read catalog for raw datasets and organized views."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._last_ingestion_metrics: IngestionMetrics | None = None
        self._init_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        """Expose the underlying SQLite connection for view creation and SQL queries."""
        return self._conn

    @property
    def last_ingestion_metrics(self) -> IngestionMetrics | None:
        """Return the telemetry snapshot from the most recent register_file/register_bytes call."""
        return self._last_ingestion_metrics

    def close(self) -> None:
        """Close the SQLite catalog connection."""
        self._conn.close()

    def __enter__(self) -> FabricCatalog:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS "_lb_datasets" (
                    "dataset_id" TEXT PRIMARY KEY,
                    "name" TEXT NOT NULL,
                    "table_name" TEXT NOT NULL UNIQUE,
                    "sha256" TEXT NOT NULL,
                    "ingested_at" TEXT NOT NULL,
                    "record_json" TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS "_lb_views" (
                    "view_id" TEXT PRIMARY KEY,
                    "kind" TEXT NOT NULL,
                    "relation_name" TEXT NOT NULL UNIQUE,
                    "sql_definition" TEXT NOT NULL,
                    "created_at" TEXT NOT NULL,
                    "descriptor_json" TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS "_lb_dashboard_modules" (
                    "module_id" TEXT PRIMARY KEY,
                    "position" INTEGER NOT NULL,
                    "created_at" TEXT NOT NULL,
                    "module_json" TEXT NOT NULL
                )
                """
            )

    def _allocate_dataset_id(self, name: str) -> str:
        base = _slugify_dataset_name(name)
        existing = {
            row["dataset_id"]
            for row in self._conn.execute('SELECT "dataset_id" FROM "_lb_datasets"').fetchall()
        }
        candidate = base
        suffix = 2
        while candidate in existing:
            candidate = f"{base}_{suffix}"
            suffix += 1
        return candidate

    def _register_parsed_datasets(
        self,
        parsed_datasets: list[ParsedDataset],
        *,
        source_name: str,
        input_bytes: int,
        decode_parse_ms: float,
        type_inference_ms: float,
        t_total_start: float,
        started_tracemalloc: bool,
    ) -> tuple[list[DatasetRecord], IngestionMetrics]:
        query_count = 0

        def _count_query(_sql: str) -> None:
            nonlocal query_count
            query_count += 1

        self._conn.set_trace_callback(_count_query)
        created_tables: list[str] = []
        created_dataset_ids: list[str] = []
        sqlite_load_ms = 0.0
        catalog_profile_ms = 0.0

        try:
            registered: list[DatasetRecord] = []
            for parsed in parsed_datasets:
                dataset_id = self._allocate_dataset_id(parsed.name)
                table_name = f"raw__{dataset_id}"
                quoted_table = quote_ident(table_name)

                col_defs = [
                    '"_lb_dataset_id" TEXT NOT NULL',
                    '"_lb_source_row" INTEGER NOT NULL',
                ]
                for col in parsed.columns:
                    if col.sqlite_type not in _VALID_SQLITE_TYPES:
                        raise ValueError(f"Unsupported SQLite type: {col.sqlite_type!r}")
                    col_defs.append(f"{quote_ident(col.column_name)} {col.sqlite_type}")

                create_sql = f"CREATE TABLE {quoted_table} ({', '.join(col_defs)})"

                insert_cols = [
                    '"_lb_dataset_id"',
                    '"_lb_source_row"',
                    *(quote_ident(col.column_name) for col in parsed.columns),
                ]
                placeholders = ", ".join(["?"] * len(insert_cols))
                insert_sql = (
                    f"INSERT INTO {quoted_table} ({', '.join(insert_cols)}) "  # noqa: S608
                    f"VALUES ({placeholders})"
                )

                t_load_start = time.perf_counter()
                with self._conn:
                    self._conn.execute(create_sql)
                    created_tables.append(table_name)
                    if parsed.row_count > 0:
                        # Avoid per-row Python trace callback overhead during bulk executemany.
                        self._conn.set_trace_callback(None)
                        try:
                            self._conn.executemany(insert_sql, parsed.iter_sqlite_rows(dataset_id))
                            query_count += 1
                        finally:
                            self._conn.set_trace_callback(_count_query)
                sqlite_load_ms += (time.perf_counter() - t_load_start) * 1000.0

                column_specs = [
                    {
                        "column_name": col.column_name,
                        "original_name": col.original_name,
                        "sqlite_type": col.sqlite_type,
                        "logical_type": col.logical_type,
                        "unit_hint": col.unit_hint,
                        "description": col.description,
                        "coercion_warnings": col.coercion_warnings,
                    }
                    for col in parsed.columns
                ]

                t_prof_start = time.perf_counter()
                attributes = self.profile_relation_columns(table_name, dataset_id, column_specs)
                catalog_profile_ms += (time.perf_counter() - t_prof_start) * 1000.0

                ingested_at = dt.datetime.now(dt.UTC).isoformat()
                record = DatasetRecord(
                    dataset_id=dataset_id,
                    name=parsed.name,
                    source_path=parsed.source_path,
                    source_format=parsed.source_format,
                    sheet_name=parsed.sheet_name,
                    sha256=parsed.sha256,
                    ingested_at=ingested_at,
                    table_name=table_name,
                    row_count=parsed.row_count,
                    sidecar_metadata=parsed.sidecar_metadata,
                    attributes=attributes,
                )

                with self._conn:
                    self._conn.execute(
                        """
                        INSERT INTO "_lb_datasets" (
                            "dataset_id", "name", "table_name", "sha256",
                            "ingested_at", "record_json"
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            record.dataset_id,
                            record.name,
                            record.table_name,
                            record.sha256,
                            record.ingested_at,
                            record.model_dump_json(),
                        ),
                    )
                    created_dataset_ids.append(record.dataset_id)
                registered.append(record)
        except Exception:
            self._conn.set_trace_callback(None)
            with self._conn:
                for ds_id in created_dataset_ids:
                    self._conn.execute(
                        'DELETE FROM "_lb_datasets" WHERE "dataset_id" = ?',
                        (ds_id,),
                    )
                for tbl in created_tables:
                    self._conn.execute(f"DROP TABLE IF EXISTS {quote_ident(tbl)}")
            raise
        finally:
            self._conn.set_trace_callback(None)

        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        total_sec = max(total_ms / 1000.0, 1e-9)
        total_rows = sum(r.row_count for r in registered)
        total_cols = sum(len(r.attributes) for r in registered)
        total_cells = sum(r.row_count * len(r.attributes) for r in registered)
        mib = input_bytes / (1024.0 * 1024.0)

        peak_mib: float | None = None
        mem_amp: float | None = None
        if started_tracemalloc:
            _, peak_bytes = tracemalloc.get_traced_memory()
            peak_mib = round(peak_bytes / (1024.0 * 1024.0), 3)
            mem_amp = round(peak_bytes / max(input_bytes, 1), 2)

        metrics = IngestionMetrics(
            dataset_ids=tuple(r.dataset_id for r in registered),
            source_name=source_name,
            source_format=registered[0].source_format,
            input_bytes=input_bytes,
            total_rows=total_rows,
            total_columns=total_cols,
            total_cells=total_cells,
            decode_parse_ms=round(decode_parse_ms, 3),
            type_inference_ms=round(type_inference_ms, 3),
            sqlite_load_ms=round(sqlite_load_ms, 3),
            catalog_profile_ms=round(catalog_profile_ms, 3),
            total_ms=round(total_ms, 3),
            rows_per_second=round(total_rows / total_sec, 1),
            cells_per_second=round(total_cells / total_sec, 1),
            mib_per_second=round(mib / total_sec, 3),
            sqlite_query_count=query_count,
            peak_memory_mib=peak_mib,
            memory_amplification_ratio=mem_amp,
        )
        self._last_ingestion_metrics = metrics
        return registered, metrics

    def register_bytes_with_metrics(
        self,
        raw_bytes: bytes,
        *,
        source_name: str,
        source_path: str | None = None,
        name: str | None = None,
        format_override: SourceFormat | None = None,
        sheet_name: str | None = None,
        all_sheets: bool = False,
        sidecar_path: Path | str | None = None,
        sidecar_data: Mapping[str, Any] | bytes | str | None = None,
        max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
        measure_memory: bool = False,
    ) -> tuple[list[DatasetRecord], IngestionMetrics]:
        """Ingest in-memory bytes into immutable raw SQLite table(s) and return metrics."""
        was_tracing = tracemalloc.is_tracing()
        started_tracemalloc = False
        if measure_memory:
            if not was_tracing:
                tracemalloc.start()
            else:
                tracemalloc.reset_peak()
            started_tracemalloc = True

        t_total_start = time.perf_counter()
        try:
            parsed_datasets, decode_parse_ms, type_inference_ms = _ingest_bytes_with_timings(
                raw_bytes,
                source_name=source_name,
                source_path=source_path if source_path is not None else source_name,
                name=name,
                format_override=format_override,
                sheet_name=sheet_name,
                all_sheets=all_sheets,
                sidecar_path=sidecar_path,
                sidecar_data=sidecar_data,
                max_decompressed_bytes=max_decompressed_bytes,
            )
            return self._register_parsed_datasets(
                parsed_datasets,
                source_name=source_name,
                input_bytes=len(raw_bytes),
                decode_parse_ms=decode_parse_ms,
                type_inference_ms=type_inference_ms,
                t_total_start=t_total_start,
                started_tracemalloc=started_tracemalloc,
            )
        finally:
            if started_tracemalloc and not was_tracing:
                tracemalloc.stop()

    def register_bytes(
        self,
        raw_bytes: bytes,
        *,
        source_name: str,
        name: str | None = None,
        format_override: SourceFormat | None = None,
        sheet_name: str | None = None,
        all_sheets: bool = False,
        sidecar_data: Mapping[str, Any] | bytes | str | None = None,
        max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
    ) -> list[DatasetRecord]:
        """Ingest raw payload bytes into immutable SQLite table(s) and persist catalog."""
        records, _ = self.register_bytes_with_metrics(
            raw_bytes,
            source_name=source_name,
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_data=sidecar_data,
            max_decompressed_bytes=max_decompressed_bytes,
        )
        return records

    def register_file_with_metrics(
        self,
        path: Path | str,
        *,
        name: str | None = None,
        format_override: SourceFormat | None = None,
        sheet_name: str | None = None,
        all_sheets: bool = False,
        sidecar_path: Path | str | None = None,
        max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
        measure_memory: bool = False,
    ) -> tuple[list[DatasetRecord], IngestionMetrics]:
        """Ingest a file into immutable SQLite table(s), profile attributes, and return metrics."""
        file_path = Path(path)
        if not file_path.exists() or not file_path.is_file():
            raise IngestionError(f"Source file not found: {file_path}")
        try:
            raw_bytes = file_path.read_bytes()
        except OSError as exc:
            raise IngestionError(f"Unable to read '{file_path}': {exc}") from exc

        return self.register_bytes_with_metrics(
            raw_bytes,
            source_name=file_path.name,
            source_path=str(file_path),
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_path=sidecar_path,
            max_decompressed_bytes=max_decompressed_bytes,
            measure_memory=measure_memory,
        )

    def register_file(
        self,
        path: Path | str,
        *,
        name: str | None = None,
        format_override: SourceFormat | None = None,
        sheet_name: str | None = None,
        all_sheets: bool = False,
        sidecar_path: Path | str | None = None,
        max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
    ) -> list[DatasetRecord]:
        """Ingest a file into immutable SQLite table(s), profile attributes, and persist catalog."""
        records, _ = self.register_file_with_metrics(
            path,
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_path=sidecar_path,
            max_decompressed_bytes=max_decompressed_bytes,
        )
        return records

    def _infer_relation_sqlite_type(self, quoted_rel: str, quoted_col: str) -> SQLiteType:
        query = (
            f"SELECT DISTINCT typeof({quoted_col}) AS t FROM {quoted_rel} "  # noqa: S608
            f"WHERE {quoted_col} IS NOT NULL"
        )
        types = {row["t"] for row in self._conn.execute(query).fetchall()}
        if not types:
            return "TEXT"
        if types == {"integer"}:
            return "INTEGER"
        if types.issubset({"integer", "real"}):
            return "REAL"
        return "TEXT"

    def _refine_text_logical_type(
        self,
        quoted_rel: str,
        quoted_col: str,
        column_name: str,
        original_name: str,
        n_non_null: int,
        n_distinct: int,
        uniqueness_ratio: float,
        coercion_warnings: tuple[str, ...],
    ) -> LogicalType:
        if n_non_null == 0:
            return "text"

        # Mixed numeric + non-numeric columns remain raw text with warnings.
        if any("Mixed numeric and non-numeric" in w for w in coercion_warnings):
            return "text"

        sample_query = (
            f"SELECT DISTINCT CAST({quoted_col} AS TEXT) AS v FROM {quoted_rel} "  # noqa: S608
            f"WHERE {quoted_col} IS NOT NULL LIMIT 200"
        )
        sample_vals = [str(row["v"]) for row in self._conn.execute(sample_query).fetchall()]
        if not sample_vals:
            return "text"
        avg_len = sum(len(v) for v in sample_vals) / len(sample_vals)
        max_len = max(len(v) for v in sample_vals)
        has_multiline = any("\n" in v or "\r" in v for v in sample_vals)
        avg_words = sum(len(v.split()) for v in sample_vals) / len(sample_vals)
        all_compact = all(bool(_COMPACT_CODE_RE.match(v)) and len(v) <= 64 for v in sample_vals)
        is_id_named = _is_identifier_name(column_name, original_name)

        if is_id_named and all_compact:
            return "identifier"
        if uniqueness_ratio == 1.0 and n_non_null >= 2 and all_compact and avg_len <= 32:
            # Distinguish compact code identifiers (e.g. SUB-001) from plain unique words/labels.
            if any(any(ch.isdigit() for ch in v) for v in sample_vals):
                return "identifier"

        # Mixed numeric + censored tokens (e.g. aligned views combining numeric and "<LOD" columns).
        if any(_parse_finite_float(v) is not None for v in sample_vals) and any(
            _looks_like_censored_token(v) for v in sample_vals
        ):
            return "text"

        is_compact_label = (
            not has_multiline and avg_len <= 48.0 and max_len <= 100 and avg_words <= 6.0
        )
        if is_compact_label:
            if n_non_null >= 3 and n_distinct < n_non_null and uniqueness_ratio <= 0.85:
                return "categorical"
            if n_non_null <= 2 and (n_distinct < n_non_null or all_compact):
                return "categorical"

        return "text"

    def _batch_non_null_and_zero_counts(
        self,
        quoted_rel: str,
        resolved_cols: list[tuple[str, SQLiteType]],
    ) -> tuple[int, list[int], list[int]]:
        """Compute total rows, non-null counts, and numeric zero counts in minimal scans."""
        if not resolved_cols:
            total_row = self._conn.execute(
                f"SELECT COUNT(*) AS cnt FROM {quoted_rel}"  # noqa: S608
            ).fetchone()
            return (int(total_row["cnt"]) if total_row is not None else 0), [], []

        n_total = 0
        non_null_counts = [0] * len(resolved_cols)
        zero_counts = [0] * len(resolved_cols)

        for start in range(0, len(resolved_cols), _BATCH_PROFILE_CHUNK):
            chunk = resolved_cols[start : start + _BATCH_PROFILE_CHUNK]
            select_parts: list[str] = []
            if start == 0:
                select_parts.append('COUNT(*) AS "__lb_total"')
            for offset, (col_name, sqlite_type) in enumerate(chunk):
                idx = start + offset
                qcol = quote_ident(col_name)
                select_parts.append(f'COUNT({qcol}) AS "nn_{idx}"')
                if sqlite_type in ("INTEGER", "REAL"):
                    select_parts.append(
                        f"SUM(CASE WHEN typeof({qcol}) IN ('integer', 'real') "
                        f'AND {qcol} = 0 THEN 1 ELSE 0 END) AS "z_{idx}"'
                    )
            batch_sql = f"SELECT {', '.join(select_parts)} FROM {quoted_rel}"  # noqa: S608
            row = self._conn.execute(batch_sql).fetchone()
            if row is None:
                continue
            if start == 0:
                n_total = int(row["__lb_total"])
            for offset, (_, sqlite_type) in enumerate(chunk):
                idx = start + offset
                non_null_counts[idx] = int(row[f"nn_{idx}"])
                if sqlite_type in ("INTEGER", "REAL"):
                    zero_counts[idx] = int(row[f"z_{idx}"] or 0)

        return n_total, non_null_counts, zero_counts

    def profile_relation_columns(
        self,
        relation_name: str,
        target_id: str,
        column_specs: list[dict[str, Any]],
    ) -> tuple[AttributeProfile, ...]:
        """Profile columns of any SQLite table or view into frozen AttributeProfile tuples."""
        quoted_rel = quote_ident(relation_name)

        resolved_cols: list[tuple[str, SQLiteType]] = []
        for spec in column_specs:
            col_name = str(spec["column_name"])
            raw_sqlite_type = spec.get("sqlite_type")
            if raw_sqlite_type in _VALID_SQLITE_TYPES:
                sqlite_type: SQLiteType = raw_sqlite_type
            else:
                sqlite_type = self._infer_relation_sqlite_type(quoted_rel, quote_ident(col_name))
            resolved_cols.append((col_name, sqlite_type))

        n_total, non_null_counts, zero_counts = self._batch_non_null_and_zero_counts(
            quoted_rel, resolved_cols
        )

        raw_cur = sqlite3.Cursor(self._conn)
        raw_cur.row_factory = None

        profiles: list[AttributeProfile] = []
        for idx, (spec, (column_name, sqlite_type)) in enumerate(
            zip(column_specs, resolved_cols, strict=True)
        ):
            original_name = str(spec.get("original_name") or column_name)
            quoted_col = quote_ident(column_name)

            unit_hint = _coerce_unit_hint(spec.get("unit_hint"))
            description = spec.get("description")
            raw_warnings = spec.get("coercion_warnings") or ()
            coercion_warnings = tuple(str(w) for w in raw_warnings)
            role_override: DashboardRole | None = spec.get("role_override")

            n_non_null = non_null_counts[idx]
            n_zero = zero_counts[idx]
            n_null = n_total - n_non_null
            null_ratio = (n_null / n_total) if n_total > 0 else 0.0

            # Single GROUP BY + window COUNT(*) OVER () fetches n_distinct and top 10 together.
            top_values: tuple[ValueFrequency, ...] = ()
            n_distinct = 0
            if n_non_null > 0:
                top_query = (
                    f"SELECT CAST({quoted_col} AS TEXT) AS val, COUNT(*) AS cnt, "  # noqa: S608
                    f"COUNT(*) OVER () AS n_distinct "
                    f"FROM {quoted_rel} WHERE {quoted_col} IS NOT NULL "
                    f"GROUP BY {quoted_col} ORDER BY cnt DESC, val ASC LIMIT 10"
                )
                top_rows = self._conn.execute(top_query).fetchall()
                if top_rows:
                    n_distinct = int(top_rows[0]["n_distinct"])
                    top_values = tuple(
                        ValueFrequency(
                            value=str(r["val"]),
                            count=int(r["cnt"]),
                            ratio=int(r["cnt"]) / n_non_null,
                        )
                        for r in top_rows
                    )

            uniqueness_ratio = (n_distinct / n_non_null) if n_non_null > 0 else 0.0

            raw_logical = spec.get("logical_type")
            if raw_logical is None:
                if sqlite_type == "INTEGER":
                    logical_type: LogicalType = "integer"
                elif sqlite_type == "REAL":
                    logical_type = "float"
                else:
                    logical_type = self._refine_text_logical_type(
                        quoted_rel,
                        quoted_col,
                        column_name,
                        original_name,
                        n_non_null,
                        n_distinct,
                        uniqueness_ratio,
                        coercion_warnings,
                    )
            elif raw_logical == "text" and sqlite_type == "TEXT":
                logical_type = self._refine_text_logical_type(
                    quoted_rel,
                    quoted_col,
                    column_name,
                    original_name,
                    n_non_null,
                    n_distinct,
                    uniqueness_ratio,
                    coercion_warnings,
                )
            else:
                logical_type = raw_logical

            numeric_summary: NumericSummary | None = None
            n_censored = 0
            censored_numeric_summary: NumericSummary | None = None
            if (
                sqlite_type in ("INTEGER", "REAL")
                and logical_type in ("integer", "float")
                and n_non_null > 0
            ):
                num_query = (
                    f"SELECT CAST({quoted_col} AS REAL) FROM {quoted_rel} "  # noqa: S608
                    f"WHERE {quoted_col} IS NOT NULL"
                )
                raw_cur.execute(num_query)
                arr = np.fromiter((row[0] for row in raw_cur), dtype=np.float64, count=n_non_null)
                finite = arr[np.isfinite(arr)]
                if finite.size > 0:
                    numeric_summary = _summarize_finite_array(finite)
            elif sqlite_type == "TEXT" and logical_type == "text" and n_non_null >= 2:
                has_mixed_warning = any(
                    "Mixed numeric and non-numeric" in w for w in coercion_warnings
                )
                maybe_censored = has_mixed_warning or any(
                    _parse_finite_float(tv.value) is not None
                    or _looks_like_censored_token(tv.value)
                    for tv in top_values
                )
                if maybe_censored:
                    txt_query = (
                        f"SELECT {quoted_col} FROM {quoted_rel} "  # noqa: S608
                        f"WHERE {quoted_col} IS NOT NULL"
                    )
                    raw_cur.execute(txt_query)
                    finite_vals: list[float] = []
                    non_numeric_count = 0
                    for (cell,) in raw_cur:
                        parsed_num = _parse_finite_float(cell)
                        if parsed_num is not None:
                            finite_vals.append(parsed_num)
                        else:
                            non_numeric_count += 1
                    n_numeric = len(finite_vals)
                    if non_numeric_count > 0 and n_numeric >= 2 and (n_numeric / n_non_null) >= 0.5:
                        finite_arr = np.asarray(finite_vals, dtype=np.float64)
                        n_censored = non_numeric_count
                        censored_numeric_summary = _summarize_finite_array(finite_arr)
                        n_zero = int(np.count_nonzero(finite_arr == 0.0))

            is_candidate_key = (
                n_total > 0
                and n_null == 0
                and n_distinct == n_total
                and sqlite_type != "REAL"
                and logical_type not in ("float", "boolean", "json_nested", "temporal")
                and (
                    logical_type == "identifier"
                    or (
                        sqlite_type == "INTEGER" and _is_identifier_name(column_name, original_name)
                    )
                )
            )

            role = _assign_dashboard_role(logical_type, is_candidate_key, role_override)

            is_discrete_groupable = (
                (role == "dimension" and n_non_null > 0)
                or (logical_type == "boolean" and n_non_null > 0)
                or (
                    sqlite_type == "INTEGER"
                    and logical_type == "integer"
                    and 2 <= n_distinct <= 15
                    and n_non_null > n_distinct
                )
            )
            is_temporal_axis = _is_temporal_axis(
                column_name,
                original_name,
                logical_type,
                role,
                unit_hint,
                numeric_summary,
            )

            profiles.append(
                AttributeProfile(
                    attribute_id=f"{target_id}:{column_name}",
                    dataset_id=target_id,
                    original_name=original_name,
                    column_name=column_name,
                    sqlite_type=sqlite_type,
                    logical_type=logical_type,
                    role=role,
                    unit_hint=unit_hint,
                    description=description,
                    n_total=n_total,
                    n_non_null=n_non_null,
                    n_null=n_null,
                    n_zero=n_zero,
                    n_distinct=n_distinct,
                    null_ratio=null_ratio,
                    uniqueness_ratio=uniqueness_ratio,
                    is_candidate_key=is_candidate_key,
                    is_discrete_groupable=is_discrete_groupable,
                    is_temporal_axis=is_temporal_axis,
                    numeric_summary=numeric_summary,
                    n_censored=n_censored,
                    censored_numeric_summary=censored_numeric_summary,
                    top_values=top_values,
                    coercion_warnings=coercion_warnings,
                )
            )

        return tuple(profiles)

    def list_datasets(self) -> list[DatasetRecord]:
        """Return all registered DatasetRecords in registration order."""
        rows = self._conn.execute(
            'SELECT "record_json" FROM "_lb_datasets" ORDER BY rowid ASC'
        ).fetchall()
        return [DatasetRecord.model_validate_json(row["record_json"]) for row in rows]

    def get_dataset(self, dataset_id: str) -> DatasetRecord:
        """Fetch a registered DatasetRecord by ID or raise CatalogNotFoundError."""
        row = self._conn.execute(
            'SELECT "record_json" FROM "_lb_datasets" WHERE "dataset_id" = ?',
            (dataset_id,),
        ).fetchone()
        if row is None:
            raise CatalogNotFoundError(f"Dataset '{dataset_id}' not found in catalog.")
        return DatasetRecord.model_validate_json(row["record_json"])

    def resolve_attribute(self, dataset: DatasetRecord, attr_ref: str) -> AttributeProfile:
        """Resolve an attribute by exact column_name or original_name (then unique case-fold)."""
        for attr in dataset.attributes:
            if attr.column_name == attr_ref:
                return attr
        for attr in dataset.attributes:
            if attr.original_name == attr_ref:
                return attr
        lowered = attr_ref.lower()
        ci_matches = [
            attr
            for attr in dataset.attributes
            if attr.column_name.lower() == lowered or attr.original_name.lower() == lowered
        ]
        if len(ci_matches) == 1:
            return ci_matches[0]
        raise CatalogNotFoundError(
            f"Attribute '{attr_ref}' not found in dataset '{dataset.dataset_id}'."
        )

    def register_view(
        self,
        view_id: str,
        kind: Literal["aligned_union", "entity_link"],
        relation_name: str,
        descriptor: OrganizedViewDescriptor,
        sql_definition: str,
    ) -> None:
        """Persist or replace an organized view descriptor and its SQL definition."""
        created_at = dt.datetime.now(dt.UTC).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO "_lb_views" (
                    "view_id", "kind", "relation_name", "sql_definition",
                    "created_at", "descriptor_json"
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT("view_id") DO UPDATE SET
                    "kind" = excluded."kind",
                    "relation_name" = excluded."relation_name",
                    "sql_definition" = excluded."sql_definition",
                    "created_at" = excluded."created_at",
                    "descriptor_json" = excluded."descriptor_json"
                """,
                (
                    view_id,
                    kind,
                    relation_name,
                    sql_definition,
                    created_at,
                    descriptor.model_dump_json(),
                ),
            )

    def get_view_descriptor(self, view_id: str) -> OrganizedViewDescriptor:
        """Fetch an OrganizedViewDescriptor by view_id or raise CatalogNotFoundError."""
        row = self._conn.execute(
            'SELECT "descriptor_json" FROM "_lb_views" WHERE "view_id" = ?',
            (view_id,),
        ).fetchone()
        if row is None:
            raise CatalogNotFoundError(f"View '{view_id}' not found in catalog.")
        return OrganizedViewDescriptor.model_validate_json(row["descriptor_json"])

    def list_views(self) -> list[OrganizedViewDescriptor]:
        """Return all registered OrganizedViewDescriptors in creation order."""
        rows = self._conn.execute(
            'SELECT "descriptor_json" FROM "_lb_views" ORDER BY rowid ASC'
        ).fetchall()
        return [OrganizedViewDescriptor.model_validate_json(row["descriptor_json"]) for row in rows]

    def get_relation_name(self, target_id: str) -> str:
        """Return the SQLite table or view name for a dataset_id or view_id."""
        ds_row = self._conn.execute(
            'SELECT "table_name" FROM "_lb_datasets" WHERE "dataset_id" = ?',
            (target_id,),
        ).fetchone()
        if ds_row is not None:
            return str(ds_row["table_name"])

        view_row = self._conn.execute(
            'SELECT "relation_name" FROM "_lb_views" WHERE "view_id" = ?',
            (target_id,),
        ).fetchone()
        if view_row is not None:
            return str(view_row["relation_name"])

        raise CatalogNotFoundError(f"Target '{target_id}' not found in catalog.")

    def fetch_rows(
        self,
        target_id: str,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Fetch rows as dictionaries from any registered dataset or view."""
        if offset < 0:
            raise ValueError("offset must be >= 0")
        if limit is not None and limit < 0:
            raise ValueError("limit must be >= 0")

        relation_name = self.get_relation_name(target_id)
        quoted_rel = quote_ident(relation_name)
        if limit is not None:
            query = f"SELECT * FROM {quoted_rel} LIMIT ? OFFSET ?"  # noqa: S608
            rows = self._conn.execute(query, (limit, offset)).fetchall()
        elif offset > 0:
            query = f"SELECT * FROM {quoted_rel} LIMIT -1 OFFSET ?"  # noqa: S608
            rows = self._conn.execute(query, (offset,)).fetchall()
        else:
            query = f"SELECT * FROM {quoted_rel}"  # noqa: S608 - quoted via quote_ident
            rows = self._conn.execute(query).fetchall()
        return [dict(row) for row in rows]

    def list_dashboard_modules(self) -> list[DashboardModuleRecord]:
        """Return persisted [00] Dashboard modules ordered by display position."""
        rows = self._conn.execute(
            'SELECT "module_json" FROM "_lb_dashboard_modules" ORDER BY "position" ASC, rowid ASC'
        ).fetchall()
        return [DashboardModuleRecord.model_validate_json(row["module_json"]) for row in rows]

    def get_dashboard_module(self, module_id: str) -> DashboardModuleRecord:
        """Fetch a persisted dashboard module by ID or raise CatalogNotFoundError."""
        row = self._conn.execute(
            'SELECT "module_json" FROM "_lb_dashboard_modules" WHERE "module_id" = ?',
            (module_id,),
        ).fetchone()
        if row is None:
            raise CatalogNotFoundError(f"Dashboard module '{module_id}' not found.")
        return DashboardModuleRecord.model_validate_json(row["module_json"])

    def save_dashboard_module(self, record: DashboardModuleRecord) -> None:
        """Insert or update a persisted dashboard module record."""
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO "_lb_dashboard_modules" (
                    "module_id", "position", "created_at", "module_json"
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT("module_id") DO UPDATE SET
                    "position" = excluded."position",
                    "created_at" = excluded."created_at",
                    "module_json" = excluded."module_json"
                """,
                (
                    record.module_id,
                    record.position,
                    record.created_at,
                    record.model_dump_json(),
                ),
            )

    def delete_dashboard_module(self, module_id: str) -> None:
        """Delete a persisted dashboard module and compact remaining positions."""
        with self._conn:
            cur = self._conn.execute(
                'DELETE FROM "_lb_dashboard_modules" WHERE "module_id" = ?',
                (module_id,),
            )
            if cur.rowcount == 0:
                raise CatalogNotFoundError(f"Dashboard module '{module_id}' not found.")
            rows = self._conn.execute(
                'SELECT "module_json" FROM "_lb_dashboard_modules" '
                'ORDER BY "position" ASC, rowid ASC'
            ).fetchall()
            for idx, row in enumerate(rows):
                rec = DashboardModuleRecord.model_validate_json(row["module_json"])
                if rec.position != idx:
                    updated = rec.model_copy(update={"position": idx})
                    self._conn.execute(
                        'UPDATE "_lb_dashboard_modules" '
                        'SET "position" = ?, "module_json" = ? WHERE "module_id" = ?',
                        (idx, updated.model_dump_json(), updated.module_id),
                    )

    def clear_dashboard_modules(self) -> None:
        """Remove all persisted modules from [00] Dashboard."""
        with self._conn:
            self._conn.execute('DELETE FROM "_lb_dashboard_modules"')
