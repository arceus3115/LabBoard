"""Repeatable deterministic ingestion benchmark suite for LabBoard's data fabric."""

from __future__ import annotations

import csv
import gzip
import io
import json
import statistics
from dataclasses import dataclass
from typing import Any

import openpyxl

from labboard_fabric.catalog import FabricCatalog
from labboard_fabric.models import IngestionMetrics, SourceFormat


@dataclass(frozen=True)
class BenchmarkWorkload:
    """Synthetic multi-format workload definition for repeatable ingestion measurements."""

    workload_id: str
    description: str
    source_name: str
    payload: bytes
    all_sheets: bool = False
    sidecar_data: dict[str, Any] | None = None
    format_override: SourceFormat | None = None


def _build_csv_10k_mixed(rows: int) -> BenchmarkWorkload:
    headers = [
        "subject_id",
        "site",
        "qc_passed",
        "scan_date",
        "notes",
        "mixed_lod [ug/mL]",
        *(f"measure_{i} (ms)" for i in range(19)),
    ]
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(headers)
    for r in range(rows):
        row = [
            f"{r:06d}",
            f"Site_{r % 5}",
            "true" if r % 2 == 0 else "false",
            f"2026-01-{(r % 28) + 1:02d}",
            "" if r % 10 == 0 else f"obs note {r}",
            "<LOD" if r == rows - 1 else f"{r * 0.1:.2f}",
            *(
                "0" if (r + c) % 15 == 0 else ("" if (r + c) % 20 == 0 else f"{(r + c) * 1.25:.3f}")
                for c in range(19)
            ),
        ]
        writer.writerow(row)
    return BenchmarkWorkload(
        workload_id="csv_10k_mixed",
        description=f"CSV {rows:,}x25 mixed (leading-zero ID, dates, 0/NULL, <LOD, 19 measures)",
        source_name="bench_mixed.csv",
        payload=buf.getvalue().encode("utf-8"),
    )


def _build_tsv_gz_5k(rows: int) -> BenchmarkWorkload:
    buf = io.StringIO(newline="")
    buf.write("# Instrument: PlateReader-Sim\n# ExportVersion: 2.1\n")
    headers = [
        "well_id",
        "cohort",
        "flag",
        "assay_date",
        *(f"signal_{i} [AU]" for i in range(12)),
    ]
    buf.write("\t".join(headers) + "\n")
    for r in range(rows):
        fields = [
            f"{r:05d}",
            f"Group_{r % 4}",
            "yes" if r % 3 == 0 else "no",
            f"2026-02-{(r % 28) + 1:02d}",
            *(
                "0" if (r + c) % 12 == 0 else ("NA" if (r + c) % 17 == 0 else f"{(r * 3 + c):.2f}")
                for c in range(12)
            ),
        ]
        buf.write("\t".join(fields) + "\n")
    raw_gz = gzip.compress(buf.getvalue().encode("utf-8"), compresslevel=6, mtime=0)
    return BenchmarkWorkload(
        workload_id="tsv_gz_5k",
        description=f"Gzipped TSV {rows:,}x16 with # preamble comments",
        source_name="plate_export.tsv.gz",
        payload=raw_gz,
    )


def _build_xlsx_5k_multisheet(rows: int) -> BenchmarkWorkload:
    half = max(1, rows // 2)
    other = max(1, rows - half)
    wb = openpyxl.Workbook(write_only=True)

    ws1 = wb.create_sheet("demographics")
    ws1.append(["participant_id", "cohort", "age (years)", "baseline_score", "enrolled_date"])
    for r in range(half):
        ws1.append(
            [
                f"{r:05d}",
                f"Cohort_{r % 3}",
                25 + (r % 50),
                0.0 if r % 11 == 0 else (None if r % 19 == 0 else round(50.0 + (r % 40) * 0.7, 2)),
                f"2025-11-{(r % 28) + 1:02d}",
            ]
        )

    ws2 = wb.create_sheet("biomarkers")
    ws2.append(["participant_id", "visit", "crp [mg/L]", "amyloid_ratio (%)", "panel_status"])
    for r in range(other):
        ws2.append(
            [
                f"{r:05d}",
                f"V{(r % 3) + 1}",
                0.0 if r % 10 == 0 else round((r % 30) * 0.45, 3),
                round(10.0 + (r % 75) * 0.8, 2),
                "pass" if r % 5 != 0 else "review",
            ]
        )

    bio = io.BytesIO()
    wb.save(bio)
    wb.close()
    return BenchmarkWorkload(
        workload_id="xlsx_5k_multisheet",
        description=f"Multi-sheet XLSX {rows:,} rows across 2 worksheets",
        source_name="clinical_bench.xlsx",
        payload=bio.getvalue(),
        all_sheets=True,
    )


def _build_json_5k_nested(rows: int) -> BenchmarkWorkload:
    records = [
        {
            "subject_code": f"SUB-{r:05d}",
            "site": f"Site_{r % 4}",
            "scan_date": f"2026-03-{(r % 28) + 1:02d}",
            "hippocampal_volume": None if r % 13 == 0 else round(3100.0 + (r % 600) * 1.1, 2),
            "acq": {
                "tr": 2.0 + (r % 4) * 0.1,
                "te": 0.03 + (r % 3) * 0.005,
                "flip_angle": 9 + (r % 5),
            },
            "qc_flags": ["motion_ok"] if r % 2 == 0 else ["motion_ok", "snr_pass"],
        }
        for r in range(rows)
    ]
    payload = json.dumps({"study": "BenchMRI", "records": records}).encode("utf-8")
    sidecar = {
        "Manufacturer": "Synthetic Systems",
        "acq.tr": {"Units": "s", "Description": "Repetition time"},
        "hippocampal_volume": {"Units": "mm³", "Description": "Bilateral hippocampal volume"},
    }
    return BenchmarkWorkload(
        workload_id="json_5k_nested",
        description=f"Nested JSON {rows:,} records + BIDS sidecar",
        source_name="ge_bench.json",
        payload=payload,
        sidecar_data=sidecar,
    )


def _build_jsonl_10k_stream(rows: int) -> BenchmarkWorkload:
    lines = [
        json.dumps(
            {
                "event_id": f"{r:06d}",
                "channel": f"CH_{r % 8}",
                "temp_c": round(20.0 + (r % 15) * 0.5, 2),
                "signal_mv": 0.0 if r % 14 == 0 else round((r % 250) * 0.35, 3),
                "ok": (r % 2 == 0),
            }
        )
        for r in range(rows)
    ]
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    return BenchmarkWorkload(
        workload_id="jsonl_10k_stream",
        description=f"JSONL {rows:,}x5 line-delimited sensor stream",
        source_name="sensor_stream.jsonl",
        payload=payload,
    )


def build_default_workloads(scale: float = 1.0) -> list[BenchmarkWorkload]:
    """Build deterministic multi-format synthetic workloads scaled by `scale` (> 0)."""
    if scale <= 0:
        raise ValueError("scale must be > 0")
    return [
        _build_csv_10k_mixed(max(20, int(10_000 * scale))),
        _build_tsv_gz_5k(max(20, int(5_000 * scale))),
        _build_xlsx_5k_multisheet(max(20, int(5_000 * scale))),
        _build_json_5k_nested(max(20, int(5_000 * scale))),
        _build_jsonl_10k_stream(max(20, int(10_000 * scale))),
    ]


def _median_metrics(
    runs: list[IngestionMetrics], mem_run: IngestionMetrics | None
) -> IngestionMetrics:
    base = runs[0]
    med_parse = round(statistics.median(r.decode_parse_ms for r in runs), 3)
    med_infer = round(statistics.median(r.type_inference_ms for r in runs), 3)
    med_load = round(statistics.median(r.sqlite_load_ms for r in runs), 3)
    med_profile = round(statistics.median(r.catalog_profile_ms for r in runs), 3)
    med_total = round(statistics.median(r.total_ms for r in runs), 3)
    total_sec = max(med_total / 1000.0, 1e-9)
    mib = base.input_bytes / (1024.0 * 1024.0)

    return IngestionMetrics(
        dataset_ids=base.dataset_ids,
        source_name=base.source_name,
        source_format=base.source_format,
        input_bytes=base.input_bytes,
        total_rows=base.total_rows,
        total_columns=base.total_columns,
        total_cells=base.total_cells,
        decode_parse_ms=med_parse,
        type_inference_ms=med_infer,
        sqlite_load_ms=med_load,
        catalog_profile_ms=med_profile,
        total_ms=med_total,
        rows_per_second=round(base.total_rows / total_sec, 1),
        cells_per_second=round(base.total_cells / total_sec, 1),
        mib_per_second=round(mib / total_sec, 3),
        sqlite_query_count=base.sqlite_query_count,
        peak_memory_mib=mem_run.peak_memory_mib if mem_run is not None else None,
        memory_amplification_ratio=(
            mem_run.memory_amplification_ratio if mem_run is not None else None
        ),
    )


def run_ingestion_benchmark_suite(
    *,
    repeats: int = 3,
    scale: float = 1.0,
    measure_memory: bool = True,
) -> list[tuple[str, str, IngestionMetrics]]:
    """Run all synthetic workloads and return median timing plus optional tracemalloc peak."""
    if repeats < 1:
        raise ValueError("repeats must be >= 1")
    workloads = build_default_workloads(scale=scale)
    results: list[tuple[str, str, IngestionMetrics]] = []

    for wl in workloads:
        timed_runs: list[IngestionMetrics] = []
        for _ in range(repeats):
            with FabricCatalog(":memory:") as catalog:
                _, metrics = catalog.register_bytes_with_metrics(
                    wl.payload,
                    source_name=wl.source_name,
                    all_sheets=wl.all_sheets,
                    sidecar_data=wl.sidecar_data,
                    format_override=wl.format_override,
                    measure_memory=False,
                )
                timed_runs.append(metrics)

        mem_metrics: IngestionMetrics | None = None
        if measure_memory:
            with FabricCatalog(":memory:") as catalog:
                _, mem_metrics = catalog.register_bytes_with_metrics(
                    wl.payload,
                    source_name=wl.source_name,
                    all_sheets=wl.all_sheets,
                    sidecar_data=wl.sidecar_data,
                    format_override=wl.format_override,
                    measure_memory=True,
                )

        results.append((wl.workload_id, wl.description, _median_metrics(timed_runs, mem_metrics)))

    return results
