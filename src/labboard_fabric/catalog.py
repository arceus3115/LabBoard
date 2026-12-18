"""Schema-on-Read SQLite catalog and NumPy-backed attribute profiler for LabBoard."""

from __future__ import annotations

import datetime as dt
import re
import sqlite3
from pathlib import Path
from typing import Any, Literal

import numpy as np

from labboard_fabric.exceptions import CatalogNotFoundError
from labboard_fabric.ingest import SQLiteType, ingest_file
from labboard_fabric.models import (
    AttributeProfile,
    DashboardRole,
    DatasetRecord,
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
_VALID_SQLITE_TYPES = frozenset({"INTEGER", "REAL", "TEXT"})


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


class FabricCatalog:
    """SQLite-backed Schema-on-Read catalog for raw datasets and organized views."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        """Expose the underlying SQLite connection for view creation and SQL queries."""
        return self._conn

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

    def register_file(
        self,
        path: Path | str,
        *,
        name: str | None = None,
        format_override: SourceFormat | None = None,
        sheet_name: str | None = None,
        all_sheets: bool = False,
        sidecar_path: Path | str | None = None,
    ) -> list[DatasetRecord]:
        """Ingest a file into immutable SQLite table(s), profile attributes, and persist catalog."""
        parsed_datasets = ingest_file(
            path,
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_path=sidecar_path,
        )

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

            row_tuples = [
                (
                    dataset_id,
                    row_idx,
                    *(row.get(col.column_name) for col in parsed.columns),
                )
                for row_idx, row in enumerate(parsed.rows, start=1)
            ]

            with self._conn:
                self._conn.execute(create_sql)
                if row_tuples:
                    self._conn.executemany(insert_sql, row_tuples)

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
            attributes = self.profile_relation_columns(table_name, dataset_id, column_specs)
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
                row_count=len(parsed.rows),
                sidecar_metadata=parsed.sidecar_metadata,
                attributes=attributes,
            )

            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO "_lb_datasets" (
                        "dataset_id", "name", "table_name", "sha256", "ingested_at", "record_json"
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
            registered.append(record)

        return registered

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
            f"SELECT CAST({quoted_col} AS TEXT) AS v FROM {quoted_rel} "  # noqa: S608
            f"WHERE {quoted_col} IS NOT NULL LIMIT 200"
        )
        sample_vals = [str(row["v"]) for row in self._conn.execute(sample_query).fetchall()]
        avg_len = sum(len(v) for v in sample_vals) / len(sample_vals)
        all_compact = all(bool(_COMPACT_CODE_RE.match(v)) and len(v) <= 64 for v in sample_vals)
        is_id_named = _is_identifier_name(column_name, original_name)

        if is_id_named and all_compact:
            return "identifier"
        if uniqueness_ratio == 1.0 and n_non_null >= 2 and all_compact and avg_len <= 32:
            # Distinguish compact code identifiers (e.g. SUB-001) from plain unique words/labels.
            if any(any(ch.isdigit() for ch in v) for v in sample_vals):
                return "identifier"

        if n_distinct <= 20 and avg_len <= 40:
            if n_non_null >= 3 and n_distinct < n_non_null and uniqueness_ratio <= 0.75:
                return "categorical"
            if n_non_null <= 2 and (n_distinct < n_non_null or all_compact):
                return "categorical"

        return "text"

    def profile_relation_columns(
        self,
        relation_name: str,
        target_id: str,
        column_specs: list[dict[str, Any]],
    ) -> tuple[AttributeProfile, ...]:
        """Profile columns of any SQLite table or view into frozen AttributeProfile tuples."""
        quoted_rel = quote_ident(relation_name)
        total_row = self._conn.execute(
            f"SELECT COUNT(*) AS cnt FROM {quoted_rel}"  # noqa: S608
        ).fetchone()
        n_total = int(total_row["cnt"]) if total_row is not None else 0

        profiles: list[AttributeProfile] = []
        for spec in column_specs:
            column_name = str(spec["column_name"])
            original_name = str(spec.get("original_name") or column_name)
            quoted_col = quote_ident(column_name)

            raw_sqlite_type = spec.get("sqlite_type")
            if raw_sqlite_type in _VALID_SQLITE_TYPES:
                sqlite_type: SQLiteType = raw_sqlite_type
            else:
                sqlite_type = self._infer_relation_sqlite_type(quoted_rel, quoted_col)

            unit_hint = _coerce_unit_hint(spec.get("unit_hint"))
            description = spec.get("description")
            raw_warnings = spec.get("coercion_warnings") or ()
            coercion_warnings = tuple(str(w) for w in raw_warnings)
            role_override: DashboardRole | None = spec.get("role_override")

            stats_query = (
                f"SELECT COUNT({quoted_col}) AS n_non_null, "  # noqa: S608
                f"COUNT(DISTINCT {quoted_col}) AS n_distinct "
                f"FROM {quoted_rel}"
            )
            stats_row = self._conn.execute(stats_query).fetchone()
            n_non_null = int(stats_row["n_non_null"])
            n_distinct = int(stats_row["n_distinct"])
            n_null = n_total - n_non_null
            null_ratio = (n_null / n_total) if n_total > 0 else 0.0
            uniqueness_ratio = (n_distinct / n_non_null) if n_non_null > 0 else 0.0

            if sqlite_type in ("INTEGER", "REAL") and n_non_null > 0:
                zero_query = f"SELECT COUNT(*) AS cnt FROM {quoted_rel} WHERE {quoted_col} = 0"  # noqa: S608
                n_zero = int(self._conn.execute(zero_query).fetchone()["cnt"])
            else:
                n_zero = 0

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
            if (
                sqlite_type in ("INTEGER", "REAL")
                and logical_type in ("integer", "float")
                and n_non_null > 0
            ):
                num_query = (
                    f"SELECT CAST({quoted_col} AS REAL) AS val FROM {quoted_rel} "  # noqa: S608
                    f"WHERE {quoted_col} IS NOT NULL"
                )
                raw_nums = [row["val"] for row in self._conn.execute(num_query).fetchall()]
                arr = np.asarray(raw_nums, dtype=np.float64)
                finite = arr[np.isfinite(arr)]
                if finite.size > 0:
                    numeric_summary = NumericSummary(
                        min=float(np.min(finite)),
                        p25=float(np.percentile(finite, 25)),
                        median=float(np.percentile(finite, 50)),
                        mean=float(np.mean(finite)),
                        p75=float(np.percentile(finite, 75)),
                        max=float(np.max(finite)),
                        stddev=float(np.std(finite, ddof=0)),
                    )

            top_values: tuple[ValueFrequency, ...] = ()
            if n_non_null > 0:
                top_query = (
                    f"SELECT CAST({quoted_col} AS TEXT) AS val, COUNT(*) AS cnt "  # noqa: S608
                    f"FROM {quoted_rel} WHERE {quoted_col} IS NOT NULL "
                    f"GROUP BY {quoted_col} ORDER BY cnt DESC, val ASC LIMIT 10"
                )
                top_rows = self._conn.execute(top_query).fetchall()
                top_values = tuple(
                    ValueFrequency(
                        value=str(r["val"]),
                        count=int(r["cnt"]),
                        ratio=int(r["cnt"]) / n_non_null,
                    )
                    for r in top_rows
                )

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
                    numeric_summary=numeric_summary,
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
