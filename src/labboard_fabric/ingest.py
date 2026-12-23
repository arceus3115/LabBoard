"""Data-agnostic ingestion for CSV, TSV, XLSX/XLSM, JSON/JSONL, gzip, and BIDS-style sidecars."""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import re
import time
import zlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import openpyxl

from labboard_fabric.exceptions import IngestionError
from labboard_fabric.models import LogicalType, SourceFormat, UnitHint

SQLiteType = Literal["INTEGER", "REAL", "TEXT"]

MAX_DECOMPRESSED_BYTES = 128 * 1024 * 1024  # 128 MiB decompression guard
_GZIP_DECOMPRESS_CHUNK = 64 * 1024
_SQLITE_INT_MIN = -(1 << 63)
_SQLITE_INT_MAX = (1 << 63) - 1

_NULL_SENTINELS = frozenset({"", "na", "n/a", "null", "nan", "none"})
_BOOL_STRINGS = frozenset({"true", "false", "yes", "no"})
_LEADING_ZERO_ID_RE = re.compile(r"^0\d+$")
_INT_RE = re.compile(r"^[+-]?\d+$")
_ISO_DATE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
_SLASH_DATE_RE = re.compile(r"^\d{4}/\d{2}/\d{2}$")
_HEADER_UNIT_RE = re.compile(
    r"^(?P<base>.+?)\s*(?:\((?P<paren>[^()]+)\)|\[(?P<bracket>[^\[\]]+)\])\s*$"
)
_NON_IDENT_RE = re.compile(r"[^A-Za-z0-9_]+")
_WRAPPER_LIST_KEYS = ("data", "records", "rows", "items", "results", "entries")
_VALID_FORMATS = frozenset({"csv", "tsv", "xlsx", "json"})
_DELIMITED_CANDIDATES = (",", ";", "\t", "|")

_UNIT_ALIASES: dict[str, str] = {
    "ms": "ms",
    "msec": "ms",
    "msecs": "ms",
    "millisecond": "ms",
    "milliseconds": "ms",
    "s": "s",
    "sec": "s",
    "secs": "s",
    "second": "s",
    "seconds": "s",
    "min": "min",
    "mins": "min",
    "minute": "min",
    "minutes": "min",
    "h": "h",
    "hr": "h",
    "hrs": "h",
    "hour": "h",
    "hours": "h",
    "mm3": "mm3",
    "mm^3": "mm3",
    "mm³": "mm3",
    "cubic mm": "mm3",
    "cm3": "cm3",
    "cm^3": "cm3",
    "cm³": "cm3",
    "cubic cm": "cm3",
    "cc": "cm3",
    "ul": "uL",
    "µl": "uL",
    "μl": "uL",
    "ml": "mL",
    "ug/ml": "ug/mL",
    "µg/ml": "ug/mL",
    "μg/ml": "ug/mL",
    "ug/l": "ug/L",
    "µg/l": "ug/L",
    "μg/l": "ug/L",
    "mg/ml": "mg/mL",
    "mg/l": "mg/L",
    "ng/ml": "ng/mL",
    "ng/l": "ng/L",
    "pg/ml": "pg/mL",
    "°c": "degC",
    "℃": "degC",
    "degc": "degC",
    "deg_c": "degC",
    "celsius": "degC",
    "%": "%",
    "pct": "%",
    "percent": "%",
    "day": "days",
    "days": "days",
    "wk": "weeks",
    "wks": "weeks",
    "week": "weeks",
    "weeks": "weeks",
    "mo": "months",
    "mos": "months",
    "month": "months",
    "months": "months",
    "yr": "years",
    "yrs": "years",
    "year": "years",
    "years": "years",
    "au": "AU",
    "a.u.": "AU",
    "tesla": "T",
    "hz": "Hz",
    "khz": "kHz",
    "mhz": "MHz",
    "mm": "mm",
    "cm": "cm",
    "mv": "mV",
}

# Case-sensitive units where SI prefix casing matters (e.g. m vs M, mL vs ML, ms vs Ms).
_CASE_SENSITIVE_UNITS: dict[str, str] = {
    "T": "T",
    "m": "m",
    "M": "M",
    "mM": "mM",
    "uM": "uM",
    "µM": "uM",
    "μM": "uM",
    "nM": "nM",
    "mV": "mV",
    "MV": "MV",
    "mL": "mL",
    "ML": "ML",
    "ms": "ms",
    "Ms": "Ms",
}


@dataclass(frozen=True)
class ParsedColumn:
    """Typed column metadata produced during ingestion before SQLite persistence."""

    original_name: str
    column_name: str
    sqlite_type: SQLiteType
    logical_type: LogicalType
    unit_hint: UnitHint
    description: str | None = None
    coercion_warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedDataset:
    """In-memory columnar representation of an ingested source table for catalog registration."""

    name: str
    source_path: str
    source_format: SourceFormat
    sheet_name: str | None
    sha256: str
    sidecar_metadata: dict[str, Any]
    columns: tuple[ParsedColumn, ...]
    column_values: tuple[tuple[int | float | str | None, ...], ...] = ()
    _rows_cache: tuple[dict[str, int | float | str | None], ...] | None = field(
        default=None, repr=False, compare=False
    )

    @property
    def row_count(self) -> int:
        """Return total ingested observation rows without allocating row dicts."""
        if self.column_values:
            return len(self.column_values[0])
        if self._rows_cache is not None:
            return len(self._rows_cache)
        return 0

    @property
    def rows(self) -> tuple[dict[str, int | float | str | None], ...]:
        """Materialize row dictionaries lazily on first access for backwards compatibility."""
        if self._rows_cache is None:
            col_names = tuple(col.column_name for col in self.columns)
            if not col_names or self.row_count == 0:
                materialized: tuple[dict[str, int | float | str | None], ...] = ()
            else:
                materialized = tuple(
                    dict(zip(col_names, values, strict=True))
                    for values in zip(*self.column_values, strict=True)
                )
            object.__setattr__(self, "_rows_cache", materialized)
        return self._rows_cache

    def iter_sqlite_rows(self, dataset_id: str) -> Iterator[tuple[Any, ...]]:
        """Yield parameterized SQLite INSERT tuples directly from columnar buffers."""
        if not self.columns or self.row_count == 0:
            return
        for row_idx, values in enumerate(zip(*self.column_values, strict=True), start=1):
            yield (dataset_id, row_idx, *values)


def normalize_unit(raw_unit: str) -> str:
    """Normalize equivalent spellings of the same unit without converting across scales."""
    cleaned = re.sub(r"\s+", " ", raw_unit.strip())
    if not cleaned:
        return cleaned
    if cleaned in _CASE_SENSITIVE_UNITS:
        return _CASE_SENSITIVE_UNITS[cleaned]
    lowered = cleaned.lower()
    if lowered in _UNIT_ALIASES:
        return _UNIT_ALIASES[lowered]
    return cleaned


def extract_header_unit(header: str) -> tuple[str, UnitHint]:
    """Extract a trailing `(unit)` or `[unit]` suffix from a header name."""
    match = _HEADER_UNIT_RE.match(header.strip())
    if not match:
        return header.strip(), UnitHint(source="none")
    raw_unit = (match.group("paren") or match.group("bracket") or "").strip()
    base = match.group("base").strip()
    if not raw_unit or not base or len(raw_unit) > 24 or len(raw_unit.split()) > 3:
        return header.strip(), UnitHint(source="none")
    return base, UnitHint(
        raw_unit=raw_unit,
        normalized_unit=normalize_unit(raw_unit),
        source="header",
    )


def sanitize_column_name(raw_name: str, index: int, used_lower: set[str]) -> str:
    """Create a deterministic, unique SQLite-friendly column identifier."""
    candidate = _NON_IDENT_RE.sub("_", raw_name.strip()).strip("_").lower()
    if not candidate:
        candidate = f"col_{index + 1}"
    if candidate[0].isdigit() or candidate.startswith("_lb_"):
        candidate = f"col_{candidate}"

    unique = candidate
    suffix = 2
    while unique.lower() in used_lower:
        unique = f"{candidate}_{suffix}"
        suffix += 1
    used_lower.add(unique.lower())
    return unique


def _detect_format_from_suffix(path: Path) -> SourceFormat:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix in (".tsv", ".tab"):
        return "tsv"
    if suffix in (".xlsx", ".xlsm"):
        return "xlsx"
    if suffix in (".json", ".jsonl", ".ndjson"):
        return "json"
    raise IngestionError(f"Unsupported file extension: {suffix or '<none>'}")


def _decompress_gzip_bounded(
    raw_bytes: bytes,
    label: str,
    max_decompressed_bytes: int,
) -> bytes:
    out = bytearray()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes), mode="rb") as gz:
            while True:
                chunk = gz.read(_GZIP_DECOMPRESS_CHUNK)
                if not chunk:
                    break
                out.extend(chunk)
                if len(out) > max_decompressed_bytes:
                    raise IngestionError(
                        f"Decompressed payload for '{label}' exceeds limit of "
                        f"{max_decompressed_bytes} bytes."
                    )
    except IngestionError:
        raise
    except (OSError, EOFError, zlib.error) as exc:
        raise IngestionError(f"Corrupt gzip archive '{label}': {exc}") from exc
    return bytes(out)


def _resolve_format_and_payload(
    raw_bytes: bytes,
    source_path: Path,
    format_override: SourceFormat | None,
    *,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> tuple[SourceFormat, bytes, Path, bool]:
    if format_override is not None and format_override not in _VALID_FORMATS:
        raise IngestionError(f"Unsupported format override: {format_override!r}")

    if source_path.suffix.lower() == ".gz":
        inner_path = Path(source_path.stem)
        if format_override is not None:
            source_format: SourceFormat = format_override
        else:
            inner_suffix = inner_path.suffix.lower()
            if inner_suffix not in (".csv", ".tsv", ".tab", ".json", ".jsonl", ".ndjson"):
                raise IngestionError(f"Unsupported gzipped file extension: '{source_path.name}'")
            source_format = _detect_format_from_suffix(inner_path)
        payload = _decompress_gzip_bounded(raw_bytes, str(source_path), max_decompressed_bytes)
        return source_format, payload, inner_path, True

    if format_override is not None:
        return format_override, raw_bytes, source_path, False
    return _detect_format_from_suffix(source_path), raw_bytes, source_path, False


def _decode_delimited_bytes(raw_bytes: bytes, label: str) -> tuple[str, str | None]:
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = raw_bytes.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise IngestionError(f"Failed to decode '{label}' as UTF-16: {exc}") from exc
        if "\x00" in text:
            raise IngestionError(f"Corrupt delimited file '{label}': contains NUL bytes.")
        return text, "utf-16"

    if b"\x00" in raw_bytes:
        raise IngestionError(f"Corrupt delimited file '{label}': contains NUL bytes.")

    try:
        return raw_bytes.decode("utf-8-sig"), None
    except UnicodeDecodeError as utf8_exc:
        try:
            text = raw_bytes.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise IngestionError(
                f"Failed to decode '{label}' as UTF-8 or Windows-1252: {exc}"
            ) from exc
        if any(ord(ch) < 32 and ch not in ("\t", "\n", "\r") for ch in text):
            raise IngestionError(
                f"Failed to decode '{label}' as UTF-8: contains binary control bytes."
            ) from utf8_exc
        return text, "cp1252"


def _decode_json_bytes(raw_bytes: bytes, label: str) -> tuple[str, str | None]:
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = raw_bytes.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise IngestionError(f"Failed to decode JSON file '{label}' as UTF-16: {exc}") from exc
        if "\x00" in text:
            raise IngestionError(f"Corrupt JSON file '{label}': contains NUL bytes.")
        return text, "utf-16"
    try:
        return raw_bytes.decode("utf-8-sig"), None
    except UnicodeDecodeError as exc:
        raise IngestionError(f"Failed to decode JSON file '{label}' as UTF-8: {exc}") from exc


def _parse_finite_float(value: Any) -> float | None:
    """Parse a scalar token into a finite float, or return None without raising."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, int):
        try:
            cand = float(value)
        except OverflowError:
            return None
        return cand if math.isfinite(cand) else None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            cand = float(stripped)
        except (ValueError, OverflowError):
            return None
        return cand if math.isfinite(cand) else None
    return None


def _parse_temporal_value(value: Any) -> str | None:
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    if len(value) < 10:
        return None
    if _ISO_DATE_RE.match(value):
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            dt.datetime.fromisoformat(normalized)
        except ValueError:
            return None
        return value
    if _SLASH_DATE_RE.match(value):
        try:
            dt.date.fromisoformat(value.replace("/", "-"))
        except ValueError:
            return None
        return value
    return None


def _infer_column_and_values(
    original_name: str,
    raw_values: list[Any],
) -> tuple[SQLiteType, LogicalType, tuple[int | float | str | None, ...], list[str]]:
    """Infer SQLite and logical types in minimal passes while enforcing LabBoard invariants."""
    cleaned: list[Any] = []
    non_null: list[Any] = []
    has_nested = False
    has_leading_zero_id = False

    for v in raw_values:
        if v is None:
            cleaned.append(None)
            continue
        if isinstance(v, str):
            stripped = v.strip()
            if not stripped or stripped.lower() in _NULL_SENTINELS:
                cleaned.append(None)
                continue
            cleaned.append(stripped)
            non_null.append(stripped)
            if (
                not has_leading_zero_id
                and len(stripped) >= 2
                and stripped[0] == "0"
                and _LEADING_ZERO_ID_RE.match(stripped) is not None
            ):
                has_leading_zero_id = True
            continue
        if isinstance(v, float):
            if math.isnan(v):
                cleaned.append(None)
                continue
            cleaned.append(v)
            non_null.append(v)
            continue
        if isinstance(v, (dict, list)):
            has_nested = True
        cleaned.append(v)
        non_null.append(v)

    warnings: list[str] = []
    if not non_null:
        return "TEXT", "text", tuple(None for _ in cleaned), warnings

    # 1. Nested dicts/lists -> serialize losslessly as JSON strings.
    if has_nested:
        serialized = tuple(
            None
            if v is None
            else (
                json.dumps(v, ensure_ascii=False, sort_keys=True)
                if isinstance(v, (dict, list))
                else (v if isinstance(v, str) else str(v))
            )
            for v in cleaned
        )
        return "TEXT", "json_nested", serialized, warnings

    # 2. Leading-zero string IDs (^0\d+) MUST remain TEXT identifiers.
    if has_leading_zero_id:
        preserved = tuple(
            None if v is None else (v if isinstance(v, str) else str(v)) for v in cleaned
        )
        return "TEXT", "identifier", preserved, warnings

    first_non_null = non_null[0]

    # 3. Booleans (native bool or explicit true/false/yes/no strings; never 0/1).
    if isinstance(first_non_null, bool) or (
        isinstance(first_non_null, str) and first_non_null.lower() in _BOOL_STRINGS
    ):
        if all(
            isinstance(v, bool) or (isinstance(v, str) and v.lower() in _BOOL_STRINGS)
            for v in non_null
        ):
            bool_vals = tuple(
                None
                if v is None
                else (("true" if v else "false") if isinstance(v, bool) else str(v).lower())
                for v in cleaned
            )
            return "TEXT", "boolean", bool_vals, warnings

    # 4. Temporal (native date/datetime/time or strict ISO/YYYY/MM/DD strings; O(1) reject).
    if _parse_temporal_value(first_non_null) is not None:
        out_temporal: list[int | float | str | None] = []
        all_temporal = True
        for v in cleaned:
            if v is None:
                out_temporal.append(None)
            else:
                parsed_t = _parse_temporal_value(v)
                if parsed_t is None:
                    all_temporal = False
                    break
                out_temporal.append(parsed_t)
        if all_temporal:
            return "TEXT", "temporal", tuple(out_temporal), warnings

    # 5. Pure integers (never bools, never leading-zero string IDs, guarded for SQLite 64-bit).
    if (isinstance(first_non_null, int) and not isinstance(first_non_null, bool)) or (
        isinstance(first_non_null, str) and _INT_RE.match(first_non_null) is not None
    ):
        int_vals: list[int | float | str | None] = []
        all_ints = True
        overflow_sample: str | None = None
        for v in cleaned:
            if v is None:
                int_vals.append(None)
                continue
            if isinstance(v, int) and not isinstance(v, bool):
                iv = v
            elif isinstance(v, str) and _INT_RE.match(v) is not None:
                iv = int(v)
            else:
                all_ints = False
                break
            if iv < _SQLITE_INT_MIN or iv > _SQLITE_INT_MAX:
                if overflow_sample is None:
                    overflow_sample = str(v)
            int_vals.append(iv)
        if all_ints:
            if overflow_sample is not None:
                warnings.append(
                    f"64-bit SQLite INTEGER overflow in '{original_name}' "
                    f"(sample: {overflow_sample!r}); preserved all integer tokens "
                    "losslessly as TEXT."
                )
                text_ints = tuple(
                    None if v is None else (v if isinstance(v, str) else str(v)) for v in cleaned
                )
                return "TEXT", "text", text_ints, warnings
            return "INTEGER", "integer", tuple(int_vals), warnings

    # 6 & 7. Pure finite floats OR mixed numeric+text in one single parse pass.
    float_vals: list[int | float | str | None] = []
    numeric_count = 0
    non_numeric_count = 0
    non_numeric_samples: list[str] = []
    seen_samples: set[str] = set()

    for v in cleaned:
        if v is None:
            if non_numeric_count == 0:
                float_vals.append(None)
            continue

        parsed_f = _parse_finite_float(v)
        if parsed_f is not None:
            numeric_count += 1
            if non_numeric_count == 0:
                float_vals.append(parsed_f)
        else:
            non_numeric_count += 1
            tok = v if isinstance(v, str) else str(v)
            if len(non_numeric_samples) < 5 and tok not in seen_samples:
                seen_samples.add(tok)
                non_numeric_samples.append(tok)

    if non_numeric_count == 0:
        return "REAL", "float", tuple(float_vals), warnings

    if numeric_count > 0:
        sample_str = ", ".join(repr(tok) for tok in non_numeric_samples)
        warnings.append(
            f"Mixed numeric and non-numeric tokens in '{original_name}' "
            f"({numeric_count} numeric, {non_numeric_count} non-numeric; "
            f"samples: {sample_str}); preserved all values as TEXT without dropping tokens."
        )

    text_vals = tuple(None if v is None else (v if isinstance(v, str) else str(v)) for v in cleaned)
    return "TEXT", "text", text_vals, warnings


def _load_sidecar(
    sidecar_path: Path | str | None = None,
    sidecar_data: Mapping[str, Any] | bytes | str | None = None,
) -> dict[str, Any]:
    if sidecar_path is not None and sidecar_data is not None:
        raise IngestionError("Specify either sidecar_path or sidecar_data, not both.")
    if sidecar_data is not None:
        if isinstance(sidecar_data, Mapping):
            return dict(sidecar_data)
        try:
            if isinstance(sidecar_data, bytes):
                raw_text = sidecar_data.decode("utf-8-sig")
            else:
                raw_text = sidecar_data
            parsed = json.loads(raw_text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IngestionError(f"Failed to parse JSON sidecar payload: {exc}") from exc
        if not isinstance(parsed, dict):
            raise IngestionError("JSON sidecar payload must contain a top-level JSON object.")
        return parsed

    if sidecar_path is None:
        return {}
    path = Path(sidecar_path)
    if not path.is_file():
        raise IngestionError(f"Sidecar file not found: {path}")
    try:
        raw_text = path.read_bytes().decode("utf-8-sig")
        parsed = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IngestionError(f"Failed to parse JSON sidecar '{path}': {exc}") from exc
    if not isinstance(parsed, dict):
        raise IngestionError(f"JSON sidecar '{path}' must contain a top-level JSON object.")
    return parsed


def _apply_sidecar_and_build_columns(
    headers: list[str],
    raw_rows: list[list[Any]],
    sidecar_raw: dict[str, Any],
    wrapper_metadata: dict[str, Any],
) -> tuple[
    tuple[ParsedColumn, ...],
    tuple[tuple[int | float | str | None, ...], ...],
    dict[str, Any],
]:
    used_lower: set[str] = set()
    column_names: list[str] = []
    base_names: list[str] = []
    header_units: list[UnitHint] = []

    for idx, header in enumerate(headers):
        col_name = sanitize_column_name(header, idx, used_lower)
        base_name, unit_hint = extract_header_unit(header)
        column_names.append(col_name)
        base_names.append(base_name)
        header_units.append(unit_hint)

    matched_sidecar_keys: set[str] = set()
    field_sidecars: list[dict[str, Any] | None] = [None] * len(headers)

    exact_lookup: dict[str, int] = {}
    lower_lookup: dict[str, int] = {}
    for idx, (orig, base, col_name) in enumerate(
        zip(headers, base_names, column_names, strict=True)
    ):
        for variant in (orig, base, col_name):
            exact_lookup.setdefault(variant, idx)
            lower_lookup.setdefault(variant.lower(), idx)

    for key, value in sidecar_raw.items():
        if not isinstance(value, dict):
            continue
        col_idx = exact_lookup.get(key)
        if col_idx is None:
            col_idx = lower_lookup.get(key.lower())
        if col_idx is not None:
            field_sidecars[col_idx] = value
            matched_sidecar_keys.add(key)

    dataset_metadata: dict[str, Any] = dict(wrapper_metadata)
    for key, value in sidecar_raw.items():
        if key not in matched_sidecar_keys:
            dataset_metadata[key] = value

    parsed_columns: list[ParsedColumn] = []
    typed_columns_data: list[tuple[int | float | str | None, ...]] = []

    for idx, (orig, col_name, unit_hint, field_meta) in enumerate(
        zip(headers, column_names, header_units, field_sidecars, strict=True)
    ):
        col_raw = [row[idx] if idx < len(row) else None for row in raw_rows]
        sqlite_type, logical_type, typed_vals, warnings = _infer_column_and_values(orig, col_raw)

        description: str | None = None
        resolved_unit = unit_hint

        if field_meta is not None:
            raw_desc = field_meta.get("Description")
            if isinstance(raw_desc, str) and raw_desc.strip():
                description = raw_desc.strip()

            raw_sidecar_unit = field_meta.get("Units")
            if isinstance(raw_sidecar_unit, str) and raw_sidecar_unit.strip():
                sc_raw = raw_sidecar_unit.strip()
                sc_norm = normalize_unit(sc_raw)
                if unit_hint.source == "header" and unit_hint.normalized_unit is not None:
                    if unit_hint.normalized_unit != sc_norm:
                        warnings.append(
                            f"Unit conflict for '{orig}': header specifies "
                            f"'{unit_hint.raw_unit}' ({unit_hint.normalized_unit}) while sidecar "
                            f"specifies '{sc_raw}' ({sc_norm}); keeping sidecar unit without "
                            "converting values."
                        )
                resolved_unit = UnitHint(
                    raw_unit=sc_raw,
                    normalized_unit=sc_norm,
                    source="sidecar",
                )

        parsed_columns.append(
            ParsedColumn(
                original_name=orig,
                column_name=col_name,
                sqlite_type=sqlite_type,
                logical_type=logical_type,
                unit_hint=resolved_unit,
                description=description,
                coercion_warnings=tuple(warnings),
            )
        )
        typed_columns_data.append(typed_vals)

    return tuple(parsed_columns), tuple(typed_columns_data), dataset_metadata


def _strip_leading_comment_lines(text: str) -> tuple[str, list[str]]:
    """Extract leading `#` comment preamble lines before the first header row."""
    stream = io.StringIO(text, newline="")
    comments: list[str] = []
    while True:
        pos = stream.tell()
        line = stream.readline()
        if not line:
            return "", comments
        stripped = line.lstrip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            comments.append(stripped[1:].strip())
            continue
        stream.seek(pos)
        return stream.read(), comments


def _detect_csv_delimiter(text: str) -> str:
    """Detect delimiter over a bounded prefix using quote-aware CSV consistency scoring."""
    sample_lines: list[str] = []
    stream = io.StringIO(text, newline="")
    for line in stream:
        stripped = line.strip()
        if not stripped:
            continue
        sample_lines.append(line.rstrip("\r\n"))
        if len(sample_lines) >= 25:
            break

    if not sample_lines:
        return ","

    sample_text = "\n".join(sample_lines)
    best_delim: str | None = None
    best_rank: tuple[float, int, int] = (-1.0, 0, -1)

    for pref_idx, delim in enumerate(_DELIMITED_CANDIDATES):
        try:
            parsed = list(csv.reader(io.StringIO(sample_text, newline=""), delimiter=delim))
        except csv.Error:
            continue
        widths = [len(row) for row in parsed if any(cell.strip() for cell in row)]
        if not widths or widths[0] <= 1:
            continue
        w0 = widths[0]
        if any(w > w0 for w in widths[1:]):
            continue
        consistent = sum(1 for w in widths if w == w0) / len(widths)
        rank = (consistent, w0, len(_DELIMITED_CANDIDATES) - pref_idx)
        if consistent >= 0.8 and rank > best_rank:
            best_rank = rank
            best_delim = delim

    if best_delim is not None:
        return best_delim

    try:
        dialect = csv.Sniffer().sniff(sample_text, delimiters=",\t;|")
        return dialect.delimiter
    except csv.Error:
        return ","


def _parse_delimited(
    raw_bytes: bytes,
    label: str,
    source_format: Literal["csv", "tsv"],
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    text, detected_encoding = _decode_delimited_bytes(raw_bytes, label)

    if not text.strip():
        raise IngestionError(f"Empty {source_format.upper()} file with no headers: '{label}'")

    body_text, preamble_comments = _strip_leading_comment_lines(text)
    if not body_text.strip():
        raise IngestionError(f"Empty {source_format.upper()} file with no headers: '{label}'")

    delimiter = "\t" if source_format == "tsv" else _detect_csv_delimiter(body_text)
    reader = csv.reader(io.StringIO(body_text, newline=""), delimiter=delimiter, strict=True)
    try:
        all_rows = list(reader)
    except csv.Error as exc:
        raise IngestionError(f"Corrupt {source_format.upper()} file '{label}': {exc}") from exc

    non_empty_rows = [row for row in all_rows if any(cell.strip() != "" for cell in row)]
    if not non_empty_rows:
        raise IngestionError(f"Empty {source_format.upper()} file with no headers: '{label}'")

    raw_headers = [cell.strip() for cell in non_empty_rows[0]]
    if not any(raw_headers):
        raise IngestionError(f"Missing header row in '{label}'")

    for row in non_empty_rows[1:]:
        if len(row) > len(raw_headers):
            extra = row[len(raw_headers) :]
            if any(cell.strip() != "" for cell in extra):
                raise IngestionError(
                    f"Corrupt {source_format.upper()} file '{label}': row has {len(row)} columns "
                    f"but header has {len(raw_headers)}."
                )

    # Trim empty trailing header columns only when data rows also have nothing there.
    max_non_empty_col = len(raw_headers)
    while max_non_empty_col > 1:
        col_idx = max_non_empty_col - 1
        if raw_headers[col_idx] != "":
            break
        if any(col_idx < len(row) and row[col_idx].strip() != "" for row in non_empty_rows[1:]):
            break
        max_non_empty_col -= 1

    headers = [
        h if h else f"col_{idx + 1}" for idx, h in enumerate(raw_headers[:max_non_empty_col])
    ]
    n_headers = len(headers)
    data_rows: list[list[Any]] = []
    for row in non_empty_rows[1:]:
        padded = list(row[:n_headers])
        if len(padded) < n_headers:
            padded.extend([""] * (n_headers - len(padded)))
        data_rows.append(padded)

    extra_meta: dict[str, Any] = {}
    if detected_encoding is not None:
        extra_meta["detected_encoding"] = detected_encoding
    if preamble_comments:
        extra_meta["preamble_comments"] = preamble_comments
    return headers, data_rows, extra_meta


def _parse_xlsx_sheets(
    raw_bytes: bytes,
    label: str,
    *,
    sheet_name: str | None,
    all_sheets: bool,
) -> list[tuple[str, list[str], list[list[Any]]]]:
    if all_sheets and sheet_name is not None:
        raise IngestionError("Specify either sheet_name or all_sheets=True, not both.")
    try:
        wb = openpyxl.load_workbook(
            filename=io.BytesIO(raw_bytes),
            read_only=True,
            data_only=True,
        )
    except Exception as exc:  # noqa: BLE001
        raise IngestionError(f"Failed to read XLSX workbook '{label}': {exc}") from exc

    try:
        if not wb.sheetnames:
            raise IngestionError(f"XLSX workbook '{label}' contains no sheets.")
        if sheet_name is not None:
            if sheet_name not in wb.sheetnames:
                raise IngestionError(
                    f"Sheet '{sheet_name}' not found in '{label}'. Available: {wb.sheetnames}"
                )
            selected_sheets = [sheet_name]
        elif all_sheets:
            selected_sheets = list(wb.sheetnames)
        else:
            active_sheet = wb.active
            active_title = (
                active_sheet.title
                if active_sheet is not None and active_sheet.title in wb.sheetnames
                else wb.sheetnames[0]
            )
            selected_sheets = [active_title]

        extracted: list[tuple[str, list[str], list[list[Any]]]] = []
        for title in selected_sheets:
            ws = wb[title]
            non_empty_rows: list[tuple[Any, ...]] = []
            for row in ws.iter_rows(values_only=True):
                if any(
                    cell is not None and (not isinstance(cell, str) or cell.strip() != "")
                    for cell in row
                ):
                    non_empty_rows.append(row)

            if not non_empty_rows:
                if all_sheets:
                    continue
                raise IngestionError(f"Sheet '{title}' in '{label}' is empty with no headers.")

            max_cols = max(len(r) for r in non_empty_rows)
            keep_indices: list[int] = []
            for col_idx in range(max_cols):
                has_val = any(
                    col_idx < len(r)
                    and r[col_idx] is not None
                    and (not isinstance(r[col_idx], str) or r[col_idx].strip() != "")
                    for r in non_empty_rows
                )
                if has_val:
                    keep_indices.append(col_idx)

            if not keep_indices:
                if all_sheets:
                    continue
                raise IngestionError(f"Sheet '{title}' in '{label}' has no non-empty columns.")

            header_row = non_empty_rows[0]
            headers: list[str] = []
            for out_idx, col_idx in enumerate(keep_indices):
                cell = header_row[col_idx] if col_idx < len(header_row) else None
                header_text = "" if cell is None else str(cell).strip()
                headers.append(header_text if header_text else f"col_{out_idx + 1}")

            data_rows: list[list[Any]] = [
                [row[col_idx] if col_idx < len(row) else None for col_idx in keep_indices]
                for row in non_empty_rows[1:]
            ]
            extracted.append((title, headers, data_rows))

        if not extracted:
            raise IngestionError(f"XLSX workbook '{label}' has no non-empty sheets.")
        return extracted
    finally:
        wb.close()


def _flatten_single_level(record: dict[str, Any]) -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, value in record.items():
        key_str = str(key)
        if isinstance(value, dict) and value:
            for sub_key, sub_val in value.items():
                flattened[f"{key_str}.{sub_key}"] = sub_val
        else:
            flattened[key_str] = value
    return flattened


def _parse_jsonl_lines(text: str, label: str) -> list[dict[str, Any]]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise IngestionError(f"Empty JSONL file with no headers: '{label}'")
    jsonl_records: list[dict[str, Any]] = []
    for line_no, line in enumerate(lines, start=1):
        try:
            item = json.loads(line)
        except json.JSONDecodeError as line_exc:
            raise IngestionError(
                f"Corrupt JSON/JSONL file '{label}' at line {line_no}: {line_exc}"
            ) from line_exc
        if not isinstance(item, dict):
            raise IngestionError(f"JSONL line {line_no} in '{label}' must be a JSON object.")
        jsonl_records.append(item)
    return jsonl_records


def _parse_json_records(
    raw_bytes: bytes,
    inner_path: Path,
    label: str,
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    text, detected_encoding = _decode_json_bytes(raw_bytes, label)
    stripped = text.strip()
    if not stripped:
        raise IngestionError(f"Empty JSON file with no headers: '{label}'")

    wrapper_metadata: dict[str, Any] = {}
    if detected_encoding is not None:
        wrapper_metadata["detected_encoding"] = detected_encoding
    records: list[dict[str, Any]]

    if inner_path.suffix.lower() in (".jsonl", ".ndjson"):
        records = _parse_jsonl_lines(stripped, label)
    else:
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            lines = [line.strip() for line in stripped.splitlines() if line.strip()]
            if len(lines) > 1:
                records = _parse_jsonl_lines(stripped, label)
            else:
                raise IngestionError(f"Corrupt JSON file '{label}': {exc}") from exc
        else:
            if isinstance(parsed, list):
                if not parsed:
                    raise IngestionError(f"Empty JSON array with no headers: '{label}'")
                if not all(isinstance(item, dict) for item in parsed):
                    raise IngestionError(f"JSON array in '{label}' must contain only JSON objects.")
                records = parsed
            elif isinstance(parsed, dict):
                selected_key: str | None = None
                for candidate_key in _WRAPPER_LIST_KEYS:
                    val = parsed.get(candidate_key)
                    if isinstance(val, list) and all(isinstance(item, dict) for item in val):
                        selected_key = candidate_key
                        break
                if selected_key is None:
                    list_keys = [
                        k
                        for k, v in parsed.items()
                        if isinstance(v, list) and v and all(isinstance(item, dict) for item in v)
                    ]
                    if len(list_keys) == 1:
                        selected_key = list_keys[0]

                if selected_key is None:
                    raise IngestionError(
                        f"JSON object in '{label}' does not contain a recognizable list of records."
                    )
                candidate_records = parsed[selected_key]
                if not candidate_records:
                    raise IngestionError(
                        f"JSON wrapper key '{selected_key}' in '{label}' is empty with no headers."
                    )
                records = candidate_records
                for k, v in parsed.items():
                    if k != selected_key:
                        wrapper_metadata[k] = v
            else:
                raise IngestionError(
                    f"JSON file '{label}' must be an array of objects, JSONL, or wrapper object."
                )

    flattened_records = [_flatten_single_level(rec) for rec in records]
    headers: list[str] = []
    seen_headers: set[str] = set()
    for rec in flattened_records:
        for key in rec:
            if key not in seen_headers:
                seen_headers.add(key)
                headers.append(key)

    if not headers:
        raise IngestionError(f"JSON records in '{label}' contain no attributes/headers.")

    data_rows: list[list[Any]] = [
        [rec.get(header) for header in headers] for rec in flattened_records
    ]
    return headers, data_rows, wrapper_metadata


def _ingest_bytes_with_timings(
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
) -> tuple[list[ParsedDataset], float, float]:
    """Ingest raw payload bytes and return (datasets, decode_parse_ms, type_inference_ms)."""
    t_parse_start = time.perf_counter()
    source_path_obj = Path(source_name)
    label = source_path if source_path is not None else source_name
    source_format, payload_bytes, inner_path, is_gzip = _resolve_format_and_payload(
        raw_bytes,
        source_path_obj,
        format_override,
        max_decompressed_bytes=max_decompressed_bytes,
    )
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    sidecar_raw = _load_sidecar(sidecar_path=sidecar_path, sidecar_data=sidecar_data)
    base_name = name.strip() if name and name.strip() else inner_path.stem

    compression_meta: dict[str, Any] = {"compression": "gzip"} if is_gzip else {}

    if source_format in ("csv", "tsv"):
        headers, data_rows, delim_meta = _parse_delimited(payload_bytes, label, source_format)
        t_parse_end = time.perf_counter()

        t_infer_start = time.perf_counter()
        merged_wrapper = {**compression_meta, **delim_meta}
        columns, col_values, metadata = _apply_sidecar_and_build_columns(
            headers, data_rows, sidecar_raw, merged_wrapper
        )
        t_infer_end = time.perf_counter()

        return (
            [
                ParsedDataset(
                    name=base_name,
                    source_path=label,
                    source_format=source_format,
                    sheet_name=None,
                    sha256=sha256_hex,
                    sidecar_metadata=metadata,
                    columns=columns,
                    column_values=col_values,
                )
            ],
            (t_parse_end - t_parse_start) * 1000.0,
            (t_infer_end - t_infer_start) * 1000.0,
        )

    if source_format == "xlsx":
        sheets = _parse_xlsx_sheets(
            payload_bytes, label, sheet_name=sheet_name, all_sheets=all_sheets
        )
        t_parse_end = time.perf_counter()

        t_infer_start = time.perf_counter()
        datasets: list[ParsedDataset] = []
        for ws_name, headers, data_rows in sheets:
            columns, col_values, metadata = _apply_sidecar_and_build_columns(
                headers, data_rows, sidecar_raw, compression_meta
            )
            dataset_name = f"{base_name}__{ws_name}" if all_sheets else base_name
            datasets.append(
                ParsedDataset(
                    name=dataset_name,
                    source_path=label,
                    source_format="xlsx",
                    sheet_name=ws_name,
                    sha256=sha256_hex,
                    sidecar_metadata=metadata,
                    columns=columns,
                    column_values=col_values,
                )
            )
        t_infer_end = time.perf_counter()
        return (
            datasets,
            (t_parse_end - t_parse_start) * 1000.0,
            (t_infer_end - t_infer_start) * 1000.0,
        )

    # JSON / JSONL / NDJSON
    headers, data_rows, wrapper_metadata = _parse_json_records(payload_bytes, inner_path, label)
    t_parse_end = time.perf_counter()

    t_infer_start = time.perf_counter()
    merged_wrapper = {**compression_meta, **wrapper_metadata}
    columns, col_values, metadata = _apply_sidecar_and_build_columns(
        headers, data_rows, sidecar_raw, merged_wrapper
    )
    t_infer_end = time.perf_counter()

    return (
        [
            ParsedDataset(
                name=base_name,
                source_path=label,
                source_format="json",
                sheet_name=None,
                sha256=sha256_hex,
                sidecar_metadata=metadata,
                columns=columns,
                column_values=col_values,
            )
        ],
        (t_parse_end - t_parse_start) * 1000.0,
        (t_infer_end - t_infer_start) * 1000.0,
    )


def ingest_bytes(
    raw_bytes: bytes,
    *,
    source_name: str,
    name: str | None = None,
    format_override: SourceFormat | None = None,
    sheet_name: str | None = None,
    all_sheets: bool = False,
    sidecar_data: Mapping[str, Any] | bytes | str | None = None,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> list[ParsedDataset]:
    """Ingest raw in-memory bytes (CSV/TSV/XLSX/XLSM/JSON/JSONL/gzip) into ParsedDataset list."""
    datasets, _, _ = _ingest_bytes_with_timings(
        raw_bytes,
        source_name=source_name,
        source_path=source_name,
        name=name,
        format_override=format_override,
        sheet_name=sheet_name,
        all_sheets=all_sheets,
        sidecar_data=sidecar_data,
        max_decompressed_bytes=max_decompressed_bytes,
    )
    return datasets


def ingest_file(
    path: Path | str,
    *,
    name: str | None = None,
    format_override: SourceFormat | None = None,
    sheet_name: str | None = None,
    all_sheets: bool = False,
    sidecar_path: Path | str | None = None,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> list[ParsedDataset]:
    """Ingest a CSV, TSV, XLSX/XLSM, JSON/JSONL, or gzip file into typed ParsedDataset objects."""
    file_path = Path(path)
    if not file_path.exists() or not file_path.is_file():
        raise IngestionError(f"Source file not found: {file_path}")

    try:
        raw_bytes = file_path.read_bytes()
    except OSError as exc:
        raise IngestionError(f"Unable to read '{file_path}': {exc}") from exc

    datasets, _, _ = _ingest_bytes_with_timings(
        raw_bytes,
        source_name=file_path.name,
        source_path=str(file_path),
        name=name,
        format_override=format_override,
        sheet_name=sheet_name,
        all_sheets=all_sheets,
        sidecar_path=sidecar_path,
        max_decompressed_bytes=max_decompressed_bytes,
    )
    return datasets
