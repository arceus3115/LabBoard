"""Zero-dependency local HTTP middleware and visibility analytics API for LabBoard."""

from __future__ import annotations

import contextlib
import csv
import email.parser
import email.policy
import io
import json
import mimetypes
import sqlite3
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from pydantic import ValidationError

from labboard_fabric.exceptions import (
    CatalogNotFoundError,
    DashboardLimitError,
    FabricError,
    IngestionError,
    LinkIntegrityError,
    SchemaAlignmentError,
    UnitConflictError,
)
from labboard_fabric.models import (
    MAX_DASHBOARD_MODULES,
    AlignmentSpec,
    DashboardModuleSpec,
    EntityLinkSpec,
    SourceFormat,
)
from labboard_fabric.visibility_api import (
    compute_entity_overlap_upset_fallback,
    compute_target_model_payload,
    compute_visibility_payload,
)
from labboard_fabric.workspace import FabricWorkspace

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_MAX_UPLOAD_BYTES = 64 * 1024 * 1024  # 64 MiB
DEFAULT_PREVIEW_ROWS = 500
MAX_PREVIEW_ROWS = 1500
_FALSE_TOKENS = frozenset({"0", "false", "no", "off"})

SUPPORTED_EXTENSIONS: tuple[str, ...] = (
    ".csv",
    ".tsv",
    ".tab",
    ".xlsx",
    ".xlsm",
    ".json",
    ".jsonl",
    ".ndjson",
    ".csv.gz",
    ".tsv.gz",
    ".tab.gz",
    ".json.gz",
    ".jsonl.gz",
    ".ndjson.gz",
)

_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)


@dataclass(frozen=True)
class UploadedFilePart:
    """Single file extracted from a multipart/form-data HTTP upload."""

    field_name: str
    filename: str
    content: bytes


@dataclass(frozen=True)
class MiddlewareResponse:
    """HTTP response envelope returned by LabBoardMiddleware.dispatch."""

    status: int
    headers: dict[str, str]
    body: bytes


def _base_security_headers(content_type: str, *, no_store: bool = False) -> dict[str, str]:
    headers = {
        "Content-Type": content_type,
        "Content-Security-Policy": _CSP_HEADER,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    if no_store:
        headers["Cache-Control"] = "no-store"
    return headers


def _json_response(status: int, payload: Any) -> MiddlewareResponse:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return MiddlewareResponse(
        status=status,
        headers=_base_security_headers("application/json; charset=utf-8", no_store=True),
        body=body,
    )


def _error_response(
    status: int,
    error_type: str,
    message: str,
    *,
    diagnostics: dict[str, Any] | None = None,
) -> MiddlewareResponse:
    err_obj: dict[str, Any] = {"type": error_type, "message": message}
    if diagnostics is not None:
        err_obj["diagnostics"] = diagnostics
    return _json_response(status, {"error": err_obj})


def parse_multipart_form_data(
    content_type: str,
    body: bytes,
) -> tuple[dict[str, list[str]], list[UploadedFilePart]]:
    """Parse a multipart/form-data body using Python stdlib email.parser."""
    if not content_type or "multipart/form-data" not in content_type.lower():
        raise IngestionError("Expected Content-Type: multipart/form-data for file upload.")
    header_prefix = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(header_prefix + body)
    if not msg.is_multipart():
        raise IngestionError("Malformed multipart/form-data upload payload.")

    fields: dict[str, list[str]] = {}
    files: list[UploadedFilePart] = []
    for part in msg.iter_parts():
        field_name = part.get_param("name", header="content-disposition")
        if not isinstance(field_name, str) or not field_name:
            continue
        raw_filename = part.get_filename()
        payload = part.get_payload(decode=True)
        payload_bytes = payload if isinstance(payload, bytes) else b""
        if raw_filename is not None:
            clean_name = Path(raw_filename.replace("\\", "/")).name.strip()
            if clean_name:
                files.append(
                    UploadedFilePart(
                        field_name=field_name,
                        filename=clean_name,
                        content=payload_bytes,
                    )
                )
        else:
            fields.setdefault(field_name, []).append(
                payload_bytes.decode("utf-8", errors="replace")
            )
    return fields, files


def _strip_all_data_suffixes(filename: str) -> str:
    p = Path(filename)
    if p.suffix.lower() == ".gz":
        p = Path(p.stem)
    return p.stem


def _sidecar_target_stem(filename: str) -> str | None:
    lower = filename.lower()
    if not lower.endswith(".json"):
        return None
    stem = Path(filename).stem
    for suffix in ("_sidecar", ".sidecar", "-sidecar"):
        if stem.lower().endswith(suffix):
            return stem[: -len(suffix)].lower()
    return None


_JSON_RECORD_WRAPPER_KEYS = frozenset({"data", "records", "rows", "items", "results", "entries"})


def _looks_like_bids_sidecar_json(raw_bytes: bytes) -> bool:
    """Return True when JSON bytes hold a BIDS metadata dictionary rather than tabular records."""
    try:
        parsed = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(parsed, dict) or not parsed:
        return False
    for key in _JSON_RECORD_WRAPPER_KEYS:
        val = parsed.get(key)
        if isinstance(val, list) and val and all(isinstance(item, dict) for item in val):
            return False
    list_of_dict_keys = [
        k
        for k, v in parsed.items()
        if isinstance(v, list) and v and all(isinstance(item, dict) for item in v)
    ]
    if len(list_of_dict_keys) == 1:
        return False
    return True


def _generate_synthetic_demo_files() -> list[tuple[str, bytes, dict[str, Any] | None]]:
    """Generate deterministic multi-site synthetic lab exports for instant GUI exploration."""
    # 1. Site Alpha MRI CSV (18 subjects, leading-zero IDs, strong age vs hippocampus association).
    alpha_buf = io.StringIO(newline="")
    alpha_buf.write("# Scanner: Siemens 3T Prisma\n# Protocol: MultiSite-Neuro-v2\n")
    writer = csv.writer(alpha_buf)
    writer.writerow(
        [
            "subject_id",
            "site",
            "age (years)",
            "hippocampus_vol [mm3]",
            "cortical_thickness [mm]",
            "TR (ms)",
            "qc_passed",
            "scan_date",
        ]
    )
    for idx in range(1, 19):
        site = "Alpha-North" if idx % 2 == 1 else "Alpha-South"
        age = 24 + idx * 3
        site_shift = 120.0 if site == "Alpha-North" else -80.0
        hipp = round(4150.0 - age * 14.5 + site_shift + ((idx * 37) % 90 - 45), 1)
        if idx == 15:
            hipp_str = "NA"
        else:
            hipp_str = str(hipp)
        cth = round(2.95 - age * 0.0065 + (0.08 if site == "Alpha-North" else -0.04), 3)
        tr_ms = 2000 + (idx % 3) * 100
        qc = "true" if idx != 12 else "false"
        writer.writerow(
            [
                f"{idx:04d}",
                site,
                age,
                hipp_str,
                cth,
                tr_ms,
                qc,
                f"2026-03-{(idx % 20) + 1:02d}",
            ]
        )
    alpha_bytes = alpha_buf.getvalue().encode("utf-8")

    # 2. Site Beta MRI JSON + BIDS sidecar (16 subjects, acq.tr in seconds -> unit conflict guard).
    beta_records = []
    for idx in range(19, 35):
        site = "Beta-East" if idx % 2 == 1 else "Beta-West"
        age = 26 + (idx - 18) * 3
        site_shift = 95.0 if site == "Beta-East" else -110.0
        hipp_val = None if idx == 31 else round(4120.0 - age * 13.8 + site_shift, 1)
        cth_val = round(2.91 - age * 0.006 + (0.05 if site == "Beta-East" else -0.06), 3)
        beta_records.append(
            {
                "subject_code": f"{idx:04d}",
                "site": site,
                "age": age,
                "hippocampal_volume": hipp_val,
                "cortical_thickness": cth_val,
                "acq": {"tr": round(2.0 + (idx % 3) * 0.1, 2), "te": 0.032},
                "scan_date": f"2026-03-{(idx % 20) + 5:02d}",
            }
        )
    beta_bytes = json.dumps({"study": "MultiSiteMRI", "records": beta_records}).encode("utf-8")
    beta_sidecar = {
        "Manufacturer": "GE Medical Systems",
        "MagneticFieldStrength": 3.0,
        "age": {"Units": "years", "Description": "Participant age at scan"},
        "hippocampal_volume": {"Units": "mm³", "Description": "Bilateral hippocampal volume"},
        "cortical_thickness": {"Units": "mm", "Description": "Mean cortical thickness"},
        "acq.tr": {"Units": "s", "Description": "Repetition time in seconds"},
    }

    # 3. Clinical Assay TSV (30 participants: 0001..0030, explicit 0.0 values + <LOD warning).
    clin_lines = [
        "participant_id\tcohort\tbiomarker_crp [mg/L]\tanalyte_lod [ug/mL]\tbaseline_score"
    ]
    cohorts = ("Control", "Treatment_Low", "Treatment_High")
    cohort_crp_base = {"Control": 4.8, "Treatment_Low": 2.9, "Treatment_High": 1.3}
    cohort_score_base = {"Control": 52.0, "Treatment_Low": 66.0, "Treatment_High": 81.0}
    for idx in range(1, 31):
        cohort = cohorts[(idx - 1) % 3]
        if idx in (6, 21):
            crp = "0.0"
        elif idx == 17:
            crp = "NA"
        else:
            crp = f"{max(0.2, cohort_crp_base[cohort] + ((idx * 19) % 10 - 5) * 0.18):.2f}"
        analyte = "<LOD" if idx in (9, 24) else f"{(1.1 + (idx % 7) * 0.45):.2f}"
        score = f"{cohort_score_base[cohort] + ((idx * 13) % 9 - 4) * 1.4:.1f}"
        clin_lines.append(f"{idx:04d}\t{cohort}\t{crp}\t{analyte}\t{score}")
    clin_bytes = ("\n".join(clin_lines) + "\n").encode("utf-8")

    return [
        ("site_alpha_mri.csv", alpha_bytes, None),
        ("site_beta_mri.json", beta_bytes, beta_sidecar),
        ("clinical_assay.tsv", clin_bytes, None),
    ]


class LabBoardMiddleware:
    """Thread-safe local HTTP controller exposing LabBoard ingestion, views, and graphs."""

    def __init__(
        self,
        db_path: Path | str = ":memory:",
        *,
        max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
    ) -> None:
        self._db_path = str(db_path)
        self._max_upload_bytes = max_upload_bytes
        self._lock = threading.RLock()
        self._op_state_lock = threading.Lock()
        self._active_ops = 0
        self._cancel_requested = threading.Event()
        self._workspace = FabricWorkspace(self._db_path)
        self._suggestion_cache: (
            tuple[tuple[Any, ...], tuple[list[dict[str, Any]], list[dict[str, Any]]]] | None
        ) = None

    @contextlib.contextmanager
    def _locked_operation(self) -> Iterator[None]:
        """Acquire the workspace lock while marking the active SQLite connection interruptible."""
        with self._lock:
            with self._op_state_lock:
                self._active_ops += 1
                if self._active_ops == 1:
                    self._cancel_requested.clear()
            try:
                yield
            finally:
                with self._op_state_lock:
                    self._active_ops = max(0, self._active_ops - 1)

    def cancel_active_operations(self) -> bool:
        """Interrupt any in-flight SQLite query without blocking on the workspace lock."""
        with self._op_state_lock:
            if self._active_ops <= 0:
                return False
            self._cancel_requested.set()
            conn = self._workspace.catalog.connection
        conn.interrupt()
        return True

    @property
    def max_upload_bytes(self) -> int:
        return self._max_upload_bytes

    @property
    def workspace(self) -> FabricWorkspace:
        return self._workspace

    def close(self) -> None:
        with self._lock:
            self._workspace.close()

    def _catalog_state_key(
        self,
        datasets: Sequence[Any],
        views: Sequence[Any],
    ) -> tuple[Any, ...]:
        return (
            tuple((d.dataset_id, d.sha256) for d in datasets),
            tuple(v.model_dump_json() for v in views),
        )

    def _suggestions(
        self,
        datasets: Sequence[Any],
        views: Sequence[Any],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (alignment, link) suggestions, cached per unchanged catalog state."""
        key = self._catalog_state_key(datasets, views)
        if self._suggestion_cache is not None and self._suggestion_cache[0] == key:
            return self._suggestion_cache[1]
        ds_ids = [d.dataset_id for d in datasets]
        target_ids = [*ds_ids, *(v.target_id for v in views)]
        align_suggestions = (
            [s.model_dump() for s in self._workspace.suggest_attribute_alignments(ds_ids)[:20]]
            if len(ds_ids) >= 2
            else []
        )
        link_suggestions = (
            [s.model_dump() for s in self._workspace.suggest_entity_links(target_ids)[:20]]
            if len(target_ids) >= 2
            else []
        )
        self._suggestion_cache = (key, (align_suggestions, link_suggestions))
        return align_suggestions, link_suggestions

    def _dashboard_payload(self, **extra: Any) -> dict[str, Any]:
        return {
            **extra,
            "modules": [m.model_dump() for m in self._workspace.list_dashboard_modules()],
            "max_modules": MAX_DASHBOARD_MODULES,
        }

    def _workspace_snapshot(self, *, include_suggestions: bool = True) -> dict[str, Any]:
        datasets = self._workspace.list_datasets()
        views = self._workspace.list_views()
        if include_suggestions:
            align_suggestions, link_suggestions = self._suggestions(datasets, views)
        else:
            align_suggestions, link_suggestions = [], []

        return {
            "datasets": [d.model_dump() for d in datasets],
            "views": [v.model_dump() for v in views],
            "dashboard_modules": [m.model_dump() for m in self._workspace.list_dashboard_modules()],
            "max_dashboard_modules": MAX_DASHBOARD_MODULES,
            "alignment_suggestions": align_suggestions,
            "link_suggestions": link_suggestions,
            "ingestion_metrics": [
                m.model_dump() for m in self._workspace.ingestion_metrics_history[-20:]
            ],
            "supported_extensions": list(SUPPORTED_EXTENSIONS),
        }

    def load_demo_study(self) -> dict[str, Any]:
        """Load the deterministic synthetic multi-site study into the workspace."""
        with self._locked_operation():
            ingested: list[dict[str, Any]] = []
            metrics_list: list[dict[str, Any]] = []
            for filename, payload, sidecar in _generate_synthetic_demo_files():
                records, metrics = self._workspace.add_dataset_bytes_with_metrics(
                    payload,
                    source_name=filename,
                    sidecar_data=sidecar,
                )
                ingested.extend(r.model_dump() for r in records)
                metrics_list.append(metrics.model_dump())
            return {
                "ingested": ingested,
                "metrics": metrics_list,
                "workspace": self._workspace_snapshot(),
            }

    def _serve_static(self, asset_name: str) -> MiddlewareResponse:
        if not asset_name or "/" in asset_name or "\\" in asset_name or ".." in asset_name:
            return _error_response(404, "NotFound", "Static asset not found.")
        target = (STATIC_DIR / asset_name).resolve()
        if target.parent != STATIC_DIR.resolve() or not target.is_file():
            return _error_response(404, "NotFound", "Static asset not found.")

        mime, _ = mimetypes.guess_type(target.name)
        if target.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        else:
            content_type = mime or "application/octet-stream"

        return MiddlewareResponse(
            status=200,
            headers=_base_security_headers(content_type, no_store=True),
            body=target.read_bytes(),
        )

    def _handle_upload(
        self,
        headers: Mapping[str, str],
        body: bytes,
        query: Mapping[str, list[str]] | None = None,
    ) -> MiddlewareResponse:
        if len(body) > self._max_upload_bytes:
            return _error_response(
                413,
                "PayloadTooLarge",
                f"Upload size ({len(body)} bytes) exceeds limit of {self._max_upload_bytes} bytes.",
            )
        content_type = ""
        for k, v in headers.items():
            if k.lower() == "content-type":
                content_type = v
                break

        fields, parts = parse_multipart_form_data(content_type, body)
        all_sheets_vals = fields.get("all_sheets", [])
        if all_sheets_vals:
            all_sheets = any(
                v.strip().lower() in ("1", "true", "yes", "on") for v in all_sheets_vals
            )
        else:
            all_sheets = True
        suggestion_vals = fields.get("include_suggestions") or (query or {}).get(
            "include_suggestions", []
        )
        include_suggestions = not (
            suggestion_vals and suggestion_vals[0].strip().lower() in _FALSE_TOKENS
        )
        fmt_vals = fields.get("format_override", [])
        raw_fmt = fmt_vals[0].strip().lower() if fmt_vals else ""
        format_override: SourceFormat | None = None
        if raw_fmt:
            if raw_fmt not in ("csv", "tsv", "xlsx", "json"):
                raise IngestionError(f"Unsupported format_override: {raw_fmt!r}")
            format_override = raw_fmt  # type: ignore[assignment]

        explicit_sidecars = [p for p in parts if p.field_name == "sidecar"]
        candidate_files = [p for p in parts if p.field_name != "sidecar"]
        if not candidate_files:
            raise IngestionError("No data files provided in upload request.")

        # Auto-pair *_sidecar.json AND standard BIDS <stem>.json sidecars uploaded with a table.
        data_parts: list[UploadedFilePart] = []
        auto_sidecars: dict[str, UploadedFilePart] = {}
        unmatched_sidecars: list[UploadedFilePart] = []

        non_json_stems = {
            _strip_all_data_suffixes(p.filename).lower()
            for p in candidate_files
            if not p.filename.lower().endswith(".json")
        }
        data_stems = {
            _strip_all_data_suffixes(p.filename).lower()
            for p in candidate_files
            if _sidecar_target_stem(p.filename) is None
        }
        for part in candidate_files:
            sc_stem = _sidecar_target_stem(part.filename)
            part_stem = _strip_all_data_suffixes(part.filename).lower()
            if sc_stem is not None and sc_stem in data_stems:
                auto_sidecars[sc_stem] = part
            elif sc_stem is not None and not data_stems:
                unmatched_sidecars.append(part)
            elif (
                part.filename.lower().endswith(".json")
                and part_stem in non_json_stems
                and _looks_like_bids_sidecar_json(part.content)
            ):
                auto_sidecars[part_stem] = part
            elif (
                part.filename.lower().endswith(".json")
                and len(candidate_files) == 1
                and _looks_like_bids_sidecar_json(part.content)
            ):
                unmatched_sidecars.append(part)
            else:
                data_parts.append(part)

        if not data_parts:
            if unmatched_sidecars:
                raise IngestionError(
                    f"'{unmatched_sidecars[0].filename}' looks like a BIDS metadata sidecar "
                    "dictionary rather than a table of records. Select the data file "
                    "(CSV/TSV/JSON) together with its sidecar."
                )
            raise IngestionError("No data files provided in upload request.")

        explicit_sidecar_bytes = explicit_sidecars[0].content if explicit_sidecars else None

        with self._locked_operation():
            ingested_records: list[dict[str, Any]] = []
            metrics_list: list[dict[str, Any]] = []
            paired_sidecars: list[dict[str, str]] = []

            for part in data_parts:
                stem_lower = _strip_all_data_suffixes(part.filename).lower()
                sidecar_bytes: bytes | None = None
                if stem_lower in auto_sidecars:
                    sidecar_bytes = auto_sidecars[stem_lower].content
                    paired_sidecars.append(
                        {
                            "data_file": part.filename,
                            "sidecar_file": auto_sidecars[stem_lower].filename,
                        }
                    )
                elif explicit_sidecar_bytes is not None and len(data_parts) == 1:
                    sidecar_bytes = explicit_sidecar_bytes
                    paired_sidecars.append(
                        {
                            "data_file": part.filename,
                            "sidecar_file": explicit_sidecars[0].filename,
                        }
                    )

                records, metrics = self._workspace.add_dataset_bytes_with_metrics(
                    part.content,
                    source_name=part.filename,
                    all_sheets=all_sheets,
                    format_override=format_override,
                    sidecar_data=sidecar_bytes,
                )
                ingested_records.extend(r.model_dump() for r in records)
                metrics_list.append(metrics.model_dump())

            return _json_response(
                201,
                {
                    "ingested": ingested_records,
                    "metrics": metrics_list,
                    "paired_sidecars": paired_sidecars,
                    "workspace": self._workspace_snapshot(include_suggestions=include_suggestions),
                },
            )

    def _parse_json_body(self, body: bytes) -> dict[str, Any]:
        if not body:
            return {}
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IngestionError(f"Invalid JSON request body: {exc}") from exc
        if not isinstance(parsed, dict):
            raise IngestionError("JSON request body must be a JSON object.")
        return parsed

    def dispatch(
        self,
        method: str,
        raw_path: str,
        headers: Mapping[str, str],
        body: bytes = b"",
    ) -> MiddlewareResponse:
        """Route an HTTP request to static assets or JSON API handlers."""
        parsed_url = urlparse(raw_path)
        path = parsed_url.path
        query = parse_qs(parsed_url.query)

        try:
            if method == "GET":
                if path in ("/", "/index.html"):
                    return self._serve_static("index.html")
                if path.startswith("/static/"):
                    return self._serve_static(unquote(path[len("/static/") :]))
                if path == "/api/health":
                    with self._locked_operation():
                        return _json_response(
                            200,
                            {
                                "status": "ok",
                                "supported_extensions": list(SUPPORTED_EXTENSIONS),
                                "dataset_count": len(self._workspace.list_datasets()),
                                "view_count": len(self._workspace.list_views()),
                            },
                        )
                if path == "/api/workspace":
                    with self._locked_operation():
                        return _json_response(200, self._workspace_snapshot())
                if path == "/api/dashboard/modules":
                    with self._locked_operation():
                        return _json_response(200, self._dashboard_payload())
                if path == "/api/views/upset":
                    raw_ids = query.get("dataset_ids", [""])[0]
                    ds_filter = [t.strip() for t in raw_ids.split(",") if t.strip()] or None
                    max_ds = min(max(int(query.get("max_datasets", ["6"])[0]), 1), 6)
                    with self._locked_operation():
                        delegate = getattr(self._workspace, "compute_entity_overlap_upset", None)
                        if callable(delegate):
                            upset = delegate(ds_filter, max_ds)
                        else:
                            upset = compute_entity_overlap_upset_fallback(
                                self._workspace, ds_filter, max_ds
                            )
                        return _json_response(200, upset)

                parts = [unquote(seg) for seg in path.strip("/").split("/") if seg]
                if len(parts) == 4 and parts[0] == "api" and parts[1] == "targets":
                    target_id = parts[2]
                    action = parts[3]
                    if action == "visibility":
                        raw_limit = int(query.get("limit", [str(DEFAULT_PREVIEW_ROWS)])[0])
                        row_limit = min(max(raw_limit, 1), MAX_PREVIEW_ROWS)
                        offset = max(int(query.get("offset", ["0"])[0]), 0)
                        with self._locked_operation():
                            payload = compute_visibility_payload(
                                self._workspace, target_id, row_limit=row_limit, offset=offset
                            )
                        return _json_response(200, payload)
                    if action == "model":
                        mode_raw = query.get("mode", ["scatter"])[0].strip().lower()
                        x_param = query.get("x", [""])[0].strip() or None
                        y_param = query.get("y", [""])[0].strip() or None
                        g_param = query.get("group", [""])[0].strip() or None
                        log_x = query.get("log_x", ["0"])[0].strip().lower() in ("1", "true", "yes")
                        log_y = query.get("log_y", ["0"])[0].strip().lower() in ("1", "true", "yes")
                        with self._locked_operation():
                            payload = compute_target_model_payload(
                                self._workspace,
                                target_id,
                                mode=mode_raw,
                                x_col=x_param,
                                y_col=y_param,
                                group_col=g_param,
                                log_x=log_x,
                                log_y=log_y,
                            )
                        return _json_response(200, payload)
                    if action == "rows":
                        limit = min(max(int(query.get("limit", ["50"])[0]), 1), 500)
                        offset = max(int(query.get("offset", ["0"])[0]), 0)
                        with self._locked_operation():
                            descriptor = self._workspace.describe_for_dashboard(target_id)
                            rows = self._workspace.query_rows(target_id, limit=limit, offset=offset)
                        return _json_response(
                            200,
                            {
                                "target_id": target_id,
                                "total_rows": descriptor.row_count,
                                "limit": limit,
                                "offset": offset,
                                "rows": rows,
                            },
                        )

                return _error_response(404, "NotFound", f"Route not found: {path}")

            if method == "POST":
                if path == "/api/operations/cancel":
                    cancelled = self.cancel_active_operations()
                    return _json_response(200, {"status": "ok", "cancelled": cancelled})
                if path == "/api/dashboard/modules":
                    payload = self._parse_json_body(body)
                    spec = DashboardModuleSpec.model_validate(payload)
                    with self._locked_operation():
                        record = self._workspace.add_dashboard_module(spec)
                        return _json_response(
                            201, self._dashboard_payload(module=record.model_dump())
                        )
                if path == "/api/dashboard/clear":
                    with self._locked_operation():
                        self._workspace.clear_dashboard_modules()
                        return _json_response(200, self._dashboard_payload())
                parts = [unquote(seg) for seg in path.strip("/").split("/") if seg]
                if len(parts) == 4 and parts[:3] == ["api", "dashboard", "modules"]:
                    module_id = parts[3]
                    payload = self._parse_json_body(body)
                    with self._locked_operation():
                        updated = self._workspace.update_dashboard_module(
                            module_id,
                            notes=payload.get("notes") if "notes" in payload else None,
                            title=payload.get("title") if "title" in payload else None,
                            position=payload.get("position") if "position" in payload else None,
                        )
                        return _json_response(
                            200, self._dashboard_payload(module=updated.model_dump())
                        )
                if (
                    len(parts) == 5
                    and parts[:3] == ["api", "dashboard", "modules"]
                    and parts[4] == "delete"
                ):
                    module_id = parts[3]
                    with self._locked_operation():
                        self._workspace.remove_dashboard_module(module_id)
                        return _json_response(200, self._dashboard_payload(removed=module_id))
                if path == "/api/datasets/upload":
                    return self._handle_upload(headers, body, query)
                if path == "/api/datasets/demo":
                    return _json_response(201, self.load_demo_study())
                if path == "/api/views/align/plan":
                    payload = self._parse_json_body(body)
                    ds_ids = payload.get("dataset_ids")
                    with self._locked_operation():
                        plan = self._workspace.plan_alignment(
                            ds_ids,
                            view_id=payload.get("view_id"),
                            title=payload.get("title"),
                            allow_unit_mismatch=bool(payload.get("allow_unit_mismatch", False)),
                            include_unmapped_attributes=bool(
                                payload.get("include_unmapped_attributes", True)
                            ),
                            min_score=float(payload.get("min_score", 0.45)),
                            replace_existing=bool(payload.get("replace_existing", False)),
                        )
                        return _json_response(200, plan)
                if path == "/api/views/align":
                    payload = self._parse_json_body(body)
                    with self._locked_operation():
                        if "aligned_attributes" in payload and "view_id" in payload:
                            spec = AlignmentSpec.model_validate(payload)
                            desc = self._workspace.create_aligned_view(spec)
                        else:
                            desc = self._workspace.auto_align_datasets(
                                payload.get("dataset_ids"),
                                view_id=payload.get("view_id"),
                                title=payload.get("title"),
                                allow_unit_mismatch=bool(payload.get("allow_unit_mismatch", False)),
                                include_unmapped_attributes=bool(
                                    payload.get("include_unmapped_attributes", True)
                                ),
                                min_score=float(payload.get("min_score", 0.45)),
                                replace_existing=bool(payload.get("replace_existing", False)),
                            )
                        return _json_response(
                            201,
                            {
                                "descriptor": desc.model_dump(),
                                "workspace": self._workspace_snapshot(),
                            },
                        )
                if path == "/api/views/link/plan":
                    payload = self._parse_json_body(body)
                    left_id = str(payload.get("left_id", "")).strip()
                    right_id = str(payload.get("right_id", "")).strip()
                    if not left_id or not right_id:
                        raise SchemaAlignmentError("Both left_id and right_id are required.")
                    join_type_raw = str(payload.get("join_type", "left")).strip().lower()
                    if join_type_raw not in ("left", "inner"):
                        raise SchemaAlignmentError(f"Unsupported join_type: {join_type_raw!r}")
                    with self._locked_operation():
                        plan = self._workspace.plan_entity_link(
                            left_id,
                            right_id,
                            view_id=payload.get("view_id"),
                            title=payload.get("title"),
                            left_keys=payload.get("left_keys"),
                            right_keys=payload.get("right_keys"),
                            join_type=join_type_raw,  # type: ignore[arg-type]
                            allow_many_to_many=bool(payload.get("allow_many_to_many", False)),
                            replace_existing=bool(payload.get("replace_existing", False)),
                        )
                        return _json_response(200, plan)
                if path == "/api/views/link/preview":
                    payload = self._parse_json_body(body)
                    spec = EntityLinkSpec.model_validate(payload)
                    with self._locked_operation():
                        diag = self._workspace.preview_entity_link(spec)
                        return _json_response(200, {"diagnostics": diag.model_dump()})
                if path == "/api/views/link":
                    payload = self._parse_json_body(body)
                    with self._locked_operation():
                        if (
                            "view_id" in payload
                            and "left_keys" in payload
                            and "right_keys" in payload
                            and not payload.get("canonicalize_keys")
                        ):
                            spec = EntityLinkSpec.model_validate(payload)
                            desc = self._workspace.create_linked_view(spec)
                        else:
                            left_id = str(payload.get("left_id", "")).strip()
                            right_id = str(payload.get("right_id", "")).strip()
                            if not left_id or not right_id:
                                raise SchemaAlignmentError(
                                    "Both left_id and right_id are required."
                                )
                            join_type_raw = str(payload.get("join_type", "left")).strip().lower()
                            if join_type_raw not in ("left", "inner"):
                                raise SchemaAlignmentError(
                                    f"Unsupported join_type: {join_type_raw!r}"
                                )
                            desc = self._workspace.create_auto_linked_view(
                                left_id,
                                right_id,
                                view_id=payload.get("view_id"),
                                title=payload.get("title"),
                                left_keys=payload.get("left_keys"),
                                right_keys=payload.get("right_keys"),
                                join_type=join_type_raw,  # type: ignore[arg-type]
                                allow_many_to_many=bool(payload.get("allow_many_to_many", False)),
                                replace_existing=bool(payload.get("replace_existing", False)),
                                canonicalize_keys=payload.get("canonicalize_keys"),
                                right_prefix=payload.get("right_prefix"),
                            )
                        return _json_response(
                            201,
                            {
                                "descriptor": desc.model_dump(),
                                "workspace": self._workspace_snapshot(),
                            },
                        )
                if path == "/api/workspace/reset":
                    payload = self._parse_json_body(body)
                    if self._db_path != ":memory:" and not payload.get("confirm", False):
                        return _error_response(
                            400,
                            "ResetConfirmationRequired",
                            "Resetting a file-backed SQLite workspace requires confirm=true.",
                        )
                    self.cancel_active_operations()
                    with self._lock:
                        self._workspace.close()
                        if self._db_path != ":memory:":
                            db_file = Path(self._db_path)
                            if db_file.exists():
                                db_file.unlink()
                        self._workspace = FabricWorkspace(self._db_path)
                        self._suggestion_cache = None
                        self._cancel_requested.clear()
                        return _json_response(200, {"workspace": self._workspace_snapshot()})

                return _error_response(404, "NotFound", f"Route not found: {path}")

            if method == "PATCH":
                parts = [unquote(seg) for seg in path.strip("/").split("/") if seg]
                if len(parts) == 4 and parts[:3] == ["api", "dashboard", "modules"]:
                    module_id = parts[3]
                    payload = self._parse_json_body(body)
                    with self._locked_operation():
                        updated = self._workspace.update_dashboard_module(
                            module_id,
                            notes=payload.get("notes") if "notes" in payload else None,
                            title=payload.get("title") if "title" in payload else None,
                            position=payload.get("position") if "position" in payload else None,
                        )
                        return _json_response(
                            200, self._dashboard_payload(module=updated.model_dump())
                        )
                return _error_response(404, "NotFound", f"Route not found: {path}")

            if method == "DELETE":
                parts = [unquote(seg) for seg in path.strip("/").split("/") if seg]
                if len(parts) == 4 and parts[:3] == ["api", "dashboard", "modules"]:
                    module_id = parts[3]
                    with self._locked_operation():
                        self._workspace.remove_dashboard_module(module_id)
                        return _json_response(200, self._dashboard_payload(removed=module_id))
                return _error_response(404, "NotFound", f"Route not found: {path}")

            return _error_response(405, "MethodNotAllowed", f"Unsupported method: {method}")

        except DashboardLimitError as exc:
            return _error_response(409, "DashboardLimitError", str(exc))
        except UnitConflictError as exc:
            return _error_response(409, "UnitConflictError", str(exc))
        except LinkIntegrityError as exc:
            return _error_response(
                409,
                "LinkIntegrityError",
                str(exc),
                diagnostics=exc.diagnostics.model_dump(),
            )
        except CatalogNotFoundError as exc:
            return _error_response(404, "CatalogNotFoundError", str(exc))
        except sqlite3.OperationalError as exc:
            if "interrupt" in str(exc).lower() or self._cancel_requested.is_set():
                return _error_response(
                    409,
                    "OperationCancelled",
                    "Operation cancelled by user or session reset.",
                )
            return _error_response(500, "DatabaseError", str(exc))
        except (IngestionError, SchemaAlignmentError, ValidationError, ValueError) as exc:
            return _error_response(400, type(exc).__name__, str(exc))
        except FabricError as exc:
            return _error_response(400, type(exc).__name__, str(exc))


def create_server(
    middleware: LabBoardMiddleware,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    """Bind a local-only ThreadingHTTPServer backed by LabBoardMiddleware."""

    class _LabBoardRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Silence default noisy stderr access logs during tests and clean CLI usage.
            return

        def _read_chunked_body(self) -> bytes | None:
            chunks = bytearray()
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    break
                size_token = line.split(b";", 1)[0].strip()
                try:
                    chunk_size = int(size_token, 16)
                except ValueError:
                    resp = _error_response(400, "InvalidChunkedBody", "Malformed chunk header.")
                    self._send_response(resp)
                    return None
                if chunk_size == 0:
                    # Consume trailing CRLF / headers after final 0-length chunk.
                    while True:
                        trailer = self.rfile.readline(65536)
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                if len(chunks) + chunk_size > middleware.max_upload_bytes:
                    resp = _error_response(
                        413,
                        "PayloadTooLarge",
                        f"Upload size exceeds limit of {middleware.max_upload_bytes} bytes.",
                    )
                    self._send_response(resp)
                    return None
                chunks.extend(self.rfile.read(chunk_size))
                self.rfile.readline(16)
            return bytes(chunks)

        def _handle(self, method: str) -> None:
            raw_len = self.headers.get("Content-Length")
            transfer_enc = (self.headers.get("Transfer-Encoding") or "").lower()
            body = b""
            if raw_len is not None:
                try:
                    content_length = int(raw_len)
                except ValueError:
                    resp = _error_response(400, "InvalidContentLength", "Invalid Content-Length.")
                    self._send_response(resp)
                    return
                if content_length < 0:
                    resp = _error_response(400, "InvalidContentLength", "Negative Content-Length.")
                    self._send_response(resp)
                    return
                if content_length > middleware.max_upload_bytes:
                    resp = _error_response(
                        413,
                        "PayloadTooLarge",
                        f"Upload size ({content_length} bytes) exceeds limit of "
                        f"{middleware.max_upload_bytes} bytes.",
                    )
                    self._send_response(resp)
                    return
                body = self.rfile.read(content_length)
            elif "chunked" in transfer_enc:
                maybe_body = self._read_chunked_body()
                if maybe_body is None:
                    return
                body = maybe_body

            hdrs = {k: v for k, v in self.headers.items()}
            resp = middleware.dispatch(method, self.path, hdrs, body)
            self._send_response(resp)

        def _send_response(self, resp: MiddlewareResponse) -> None:
            try:
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(resp.body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(resp.body)
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_PATCH(self) -> None:  # noqa: N802
            self._handle("PATCH")

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle("DELETE")

    return ThreadingHTTPServer((host, port), _LabBoardRequestHandler)
