"""Data-agnostic ingestion for CSV, TSV, XLSX, JSON/JSONL, and BIDS-style JSON sidecars."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import openpyxl

from labboard_fabric.exceptions import IngestionError
from labboard_fabric.models import LogicalType, SourceFormat, UnitHint

SQLiteType = Literal["INTEGER", "REAL", "TEXT"]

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
    "mg/ml": "mg/mL",
    "°c": "degC",
    "℃": "degC",
    "degc": "degC",
    "deg_c": "degC",
    "celsius": "degC",
    "%": "%",
    "pct": "%",
    "percent": "%",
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
    """In-memory representation of an ingested source table ready for catalog registration."""

    name: str
    source_path: str
    source_format: SourceFormat
    sheet_name: str | None
    sha256: str
    sidecar_metadata: dict[str, Any]
    columns: tuple[ParsedColumn, ...]
    rows: tuple[dict[str, int | float | str | None], ...]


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


def _detect_format(path: Path, format_override: SourceFormat | None) -> SourceFormat:
    if format_override is not None:
        if format_override not in ("csv", "tsv", "xlsx", "json"):
            raise IngestionError(f"Unsupported format override: {format_override!r}")
        return format_override
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix in (".tsv", ".tab"):
        return "tsv"
    if suffix == ".xlsx":
        return "xlsx"
    if suffix in (".json", ".jsonl", ".ndjson"):
        return "json"
    raise IngestionError(f"Unsupported file extension: {suffix or '<none>'}")


def _is_null_token(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str) and value.strip().lower() in _NULL_SENTINELS:
        return True
    return False


def _is_finite_float_str(token: str) -> bool:
    try:
        parsed = float(token)
    except ValueError:
        return False
    return math.isfinite(parsed)


def _parse_temporal_value(value: Any) -> str | None:
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    token = value.strip()
    if _ISO_DATE_RE.match(token):
        normalized = token[:-1] + "+00:00" if token.endswith("Z") else token
        try:
            dt.datetime.fromisoformat(normalized)
        except ValueError:
            return None
        return token
    if _SLASH_DATE_RE.match(token):
        try:
            dt.date.fromisoformat(token.replace("/", "-"))
        except ValueError:
            return None
        return token
    return None


def _is_numeric_raw_value(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        token = value.strip()
        if _LEADING_ZERO_ID_RE.match(token):
            return False
        return _is_finite_float_str(token)
    return False


def _infer_column_and_values(
    original_name: str,
    raw_values: list[Any],
) -> tuple[SQLiteType, LogicalType, list[int | float | str | None], list[str]]:
    """Infer SQLite and logical types while enforcing LabBoard data-integrity invariants."""
    cleaned: list[Any] = [None if _is_null_token(v) else v for v in raw_values]
    non_null = [v for v in cleaned if v is not None]
    warnings: list[str] = []

    if not non_null:
        return "TEXT", "text", [None] * len(cleaned), warnings

    # 1. Nested dicts/lists -> serialize losslessly as JSON strings.
    if any(isinstance(v, (dict, list)) for v in non_null):
        serialized: list[int | float | str | None] = []
        for v in cleaned:
            if v is None:
                serialized.append(None)
            elif isinstance(v, (dict, list)):
                serialized.append(json.dumps(v, ensure_ascii=False, sort_keys=True))
            else:
                serialized.append(str(v).strip() if isinstance(v, str) else str(v))
        return "TEXT", "json_nested", serialized, warnings

    # 2. Leading-zero string IDs (^0\d+) MUST remain TEXT identifiers.
    if any(isinstance(v, str) and _LEADING_ZERO_ID_RE.match(v.strip()) for v in non_null):
        preserved = [
            None if v is None else (v.strip() if isinstance(v, str) else str(v)) for v in cleaned
        ]
        return "TEXT", "identifier", preserved, warnings

    # 3. Booleans (native bool or explicit true/false/yes/no strings; never 0/1).
    if all(
        isinstance(v, bool) or (isinstance(v, str) and v.strip().lower() in _BOOL_STRINGS)
        for v in non_null
    ):
        bool_vals: list[int | float | str | None] = []
        for v in cleaned:
            if v is None:
                bool_vals.append(None)
            elif isinstance(v, bool):
                bool_vals.append("true" if v else "false")
            else:
                bool_vals.append(str(v).strip().lower())
        return "TEXT", "boolean", bool_vals, warnings

    # 4. Temporal (native date/datetime or strict ISO/YYYY-MM-DD strings).
    temporal_parsed = [_parse_temporal_value(v) for v in non_null]
    if all(item is not None for item in temporal_parsed):
        out_temporal: list[int | float | str | None] = [
            None if v is None else _parse_temporal_value(v) for v in cleaned
        ]
        return "TEXT", "temporal", out_temporal, warnings

    # 5. Pure integers (never bools, never leading-zero string IDs).
    if all(
        (isinstance(v, int) and not isinstance(v, bool))
        or (isinstance(v, str) and bool(_INT_RE.match(v.strip())))
        for v in non_null
    ):
        int_vals: list[int | float | str | None] = [
            None if v is None else int(v.strip() if isinstance(v, str) else v) for v in cleaned
        ]
        return "INTEGER", "integer", int_vals, warnings

    # 6. Pure finite floats / mixed int+float.
    if all(_is_numeric_raw_value(v) for v in non_null):
        float_vals: list[int | float | str | None] = [
            None if v is None else float(v.strip() if isinstance(v, str) else v) for v in cleaned
        ]
        return "REAL", "float", float_vals, warnings

    # 7. Mixed numeric and non-numeric tokens: NEVER drop tokens to NULL; preserve as TEXT + warn.
    numeric_count = sum(1 for v in non_null if _is_numeric_raw_value(v))
    non_numeric_tokens = [
        v.strip() if isinstance(v, str) else str(v)
        for v in non_null
        if not _is_numeric_raw_value(v)
    ]
    if numeric_count > 0 and non_numeric_tokens:
        unique_samples = list(dict.fromkeys(non_numeric_tokens))[:5]
        sample_str = ", ".join(repr(tok) for tok in unique_samples)
        warnings.append(
            f"Mixed numeric and non-numeric tokens in '{original_name}' "
            f"({numeric_count} numeric, {len(non_numeric_tokens)} non-numeric; "
            f"samples: {sample_str}); preserved all values as TEXT without dropping tokens."
        )

    text_vals: list[int | float | str | None] = [
        None if v is None else (v.strip() if isinstance(v, str) else str(v)) for v in cleaned
    ]
    return "TEXT", "text", text_vals, warnings


def _load_sidecar(sidecar_path: Path | str | None) -> dict[str, Any]:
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
    tuple[ParsedColumn, ...], tuple[dict[str, int | float | str | None], ...], dict[str, Any]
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

    # Match per-field sidecar dict entries to columns; keep remaining entries as dataset metadata.
    matched_sidecar_keys: set[str] = set()
    field_sidecars: list[dict[str, Any] | None] = [None] * len(headers)

    # Build lookup index from key variants -> column index.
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
    typed_columns_data: list[list[int | float | str | None]] = []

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

    num_rows = len(raw_rows)
    row_dicts: list[dict[str, int | float | str | None]] = []
    for row_idx in range(num_rows):
        row_dict: dict[str, int | float | str | None] = {
            col.column_name: typed_columns_data[col_idx][row_idx]
            for col_idx, col in enumerate(parsed_columns)
        }
        row_dicts.append(row_dict)

    return tuple(parsed_columns), tuple(row_dicts), dataset_metadata


def _detect_csv_delimiter(text: str) -> str:
    first_non_empty = ""
    for line in text.splitlines():
        if line.strip():
            first_non_empty = line
            break
    if "," in first_non_empty:
        return ","
    sample = "\n".join(text.splitlines()[:20])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        return dialect.delimiter
    except csv.Error:
        return ","


def _parse_delimited(
    raw_bytes: bytes,
    path: Path,
    source_format: Literal["csv", "tsv"],
) -> tuple[list[str], list[list[Any]]]:
    if b"\x00" in raw_bytes:
        raise IngestionError(f"Corrupt {source_format.upper()} file '{path}': contains NUL bytes.")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError(f"Failed to decode '{path}' as UTF-8: {exc}") from exc

    if not text.strip():
        raise IngestionError(f"Empty {source_format.upper()} file with no headers: '{path}'")

    delimiter = "\t" if source_format == "tsv" else _detect_csv_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        all_rows = list(reader)
    except csv.Error as exc:
        raise IngestionError(f"Corrupt {source_format.upper()} file '{path}': {exc}") from exc

    non_empty_rows = [row for row in all_rows if any(cell.strip() != "" for cell in row)]
    if not non_empty_rows:
        raise IngestionError(f"Empty {source_format.upper()} file with no headers: '{path}'")

    raw_headers = [cell.strip() for cell in non_empty_rows[0]]
    if not any(raw_headers):
        raise IngestionError(f"Missing header row in '{path}'")

    # Trim empty trailing header columns only if data rows also have nothing there.
    max_non_empty_col = len(raw_headers)
    for row in non_empty_rows[1:]:
        if len(row) > len(raw_headers):
            extra = row[len(raw_headers) :]
            if any(cell.strip() != "" for cell in extra):
                raise IngestionError(
                    f"Corrupt {source_format.upper()} file '{path}': row has {len(row)} columns "
                    f"but header has {len(raw_headers)}."
                )

    headers = [
        h if h else f"col_{idx + 1}" for idx, h in enumerate(raw_headers[:max_non_empty_col])
    ]
    data_rows: list[list[Any]] = []
    for row in non_empty_rows[1:]:
        padded = list(row[: len(headers)])
        if len(padded) < len(headers):
            padded.extend([""] * (len(headers) - len(padded)))
        data_rows.append(padded)

    return headers, data_rows


def _parse_xlsx_sheets(
    path: Path,
    *,
    sheet_name: str | None,
    all_sheets: bool,
) -> list[tuple[str, list[str], list[list[Any]]]]:
    if all_sheets and sheet_name is not None:
        raise IngestionError("Specify either sheet_name or all_sheets=True, not both.")
    try:
        wb = openpyxl.load_workbook(filename=path, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise IngestionError(f"Failed to read XLSX workbook '{path}': {exc}") from exc

    try:
        if not wb.sheetnames:
            raise IngestionError(f"XLSX workbook '{path}' contains no sheets.")
        if sheet_name is not None:
            if sheet_name not in wb.sheetnames:
                raise IngestionError(
                    f"Sheet '{sheet_name}' not found in '{path}'. Available: {wb.sheetnames}"
                )
            selected_sheets = [sheet_name]
        elif all_sheets:
            selected_sheets = list(wb.sheetnames)
        else:
            active_title = wb.active.title if wb.active is not None else wb.sheetnames[0]
            selected_sheets = [active_title]

        extracted: list[tuple[str, list[str], list[list[Any]]]] = []
        for title in selected_sheets:
            ws = wb[title]
            raw_matrix = [list(row) for row in ws.iter_rows(values_only=True)]

            # Drop completely empty rows (None or whitespace-only strings).
            non_empty_rows = [
                row
                for row in raw_matrix
                if any(
                    cell is not None and (not isinstance(cell, str) or cell.strip() != "")
                    for cell in row
                )
            ]
            if not non_empty_rows:
                if all_sheets:
                    continue
                raise IngestionError(f"Sheet '{title}' in '{path}' is empty with no headers.")

            # Find rightmost non-empty column across header and all rows.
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
                raise IngestionError(f"Sheet '{title}' in '{path}' has no non-empty columns.")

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
            raise IngestionError(f"XLSX workbook '{path}' has no non-empty sheets.")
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


def _parse_jsonl_lines(text: str, path: Path) -> list[dict[str, Any]]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise IngestionError(f"Empty JSONL file with no headers: '{path}'")
    jsonl_records: list[dict[str, Any]] = []
    for line_no, line in enumerate(lines, start=1):
        try:
            item = json.loads(line)
        except json.JSONDecodeError as line_exc:
            raise IngestionError(
                f"Corrupt JSON/JSONL file '{path}' at line {line_no}: {line_exc}"
            ) from line_exc
        if not isinstance(item, dict):
            raise IngestionError(f"JSONL line {line_no} in '{path}' must be a JSON object.")
        jsonl_records.append(item)
    return jsonl_records


def _parse_json_records(
    raw_bytes: bytes,
    path: Path,
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError(f"Failed to decode JSON file '{path}' as UTF-8: {exc}") from exc

    stripped = text.strip()
    if not stripped:
        raise IngestionError(f"Empty JSON file with no headers: '{path}'")

    wrapper_metadata: dict[str, Any] = {}
    records: list[dict[str, Any]]

    if path.suffix.lower() in (".jsonl", ".ndjson"):
        records = _parse_jsonl_lines(stripped, path)
    else:
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            lines = [line.strip() for line in stripped.splitlines() if line.strip()]
            if len(lines) > 1:
                records = _parse_jsonl_lines(stripped, path)
            else:
                raise IngestionError(f"Corrupt JSON file '{path}': {exc}") from exc
        else:
            if isinstance(parsed, list):
                if not parsed:
                    raise IngestionError(f"Empty JSON array with no headers: '{path}'")
                if not all(isinstance(item, dict) for item in parsed):
                    raise IngestionError(f"JSON array in '{path}' must contain only JSON objects.")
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
                        f"JSON object in '{path}' does not contain a recognizable list of records."
                    )
                candidate_records = parsed[selected_key]
                if not candidate_records:
                    raise IngestionError(
                        f"JSON wrapper key '{selected_key}' in '{path}' is empty with no headers."
                    )
                records = candidate_records
                for k, v in parsed.items():
                    if k != selected_key:
                        wrapper_metadata[k] = v
            else:
                raise IngestionError(
                    f"JSON file '{path}' must be an array of objects, JSONL, or wrapper object."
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
        raise IngestionError(f"JSON records in '{path}' contain no attributes/headers.")

    data_rows: list[list[Any]] = [
        [rec.get(header) for header in headers] for rec in flattened_records
    ]
    return headers, data_rows, wrapper_metadata


def ingest_file(
    path: Path | str,
    *,
    name: str | None = None,
    format_override: SourceFormat | None = None,
    sheet_name: str | None = None,
    all_sheets: bool = False,
    sidecar_path: Path | str | None = None,
) -> list[ParsedDataset]:
    """Ingest a CSV, TSV, XLSX, or JSON/JSONL file into typed ParsedDataset objects."""
    file_path = Path(path)
    if not file_path.exists() or not file_path.is_file():
        raise IngestionError(f"Source file not found: {file_path}")

    source_format = _detect_format(file_path, format_override)
    try:
        raw_bytes = file_path.read_bytes()
    except OSError as exc:
        raise IngestionError(f"Unable to read '{file_path}': {exc}") from exc

    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    sidecar_raw = _load_sidecar(sidecar_path)
    base_name = name.strip() if name and name.strip() else file_path.stem

    if source_format in ("csv", "tsv"):
        headers, data_rows = _parse_delimited(raw_bytes, file_path, source_format)
        columns, rows, metadata = _apply_sidecar_and_build_columns(
            headers, data_rows, sidecar_raw, {}
        )
        return [
            ParsedDataset(
                name=base_name,
                source_path=str(file_path),
                source_format=source_format,
                sheet_name=None,
                sha256=sha256_hex,
                sidecar_metadata=metadata,
                columns=columns,
                rows=rows,
            )
        ]

    if source_format == "xlsx":
        sheets = _parse_xlsx_sheets(file_path, sheet_name=sheet_name, all_sheets=all_sheets)
        datasets: list[ParsedDataset] = []
        for ws_name, headers, data_rows in sheets:
            columns, rows, metadata = _apply_sidecar_and_build_columns(
                headers, data_rows, sidecar_raw, {}
            )
            dataset_name = f"{base_name}__{ws_name}" if all_sheets else base_name
            datasets.append(
                ParsedDataset(
                    name=dataset_name,
                    source_path=str(file_path),
                    source_format="xlsx",
                    sheet_name=ws_name,
                    sha256=sha256_hex,
                    sidecar_metadata=metadata,
                    columns=columns,
                    rows=rows,
                )
            )
        return datasets

    # JSON / JSONL / NDJSON
    headers, data_rows, wrapper_metadata = _parse_json_records(raw_bytes, file_path)
    columns, rows, metadata = _apply_sidecar_and_build_columns(
        headers, data_rows, sidecar_raw, wrapper_metadata
    )
    return [
        ParsedDataset(
            name=base_name,
            source_path=str(file_path),
            source_format="json",
            sheet_name=None,
            sha256=sha256_hex,
            sidecar_metadata=metadata,
            columns=columns,
            rows=rows,
        )
    ]
