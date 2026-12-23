#!/usr/bin/env python3
"""Run repeatable ingestion & catalog performance benchmarks for labboard_fabric."""

from __future__ import annotations

import argparse
import json
import sys

from labboard_fabric.benchmarks import run_ingestion_benchmark_suite


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark labboard_fabric multi-format ingestion and SQLite profiling."
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=3,
        help="Number of timed repetitions per workload (median reported).",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=1.0,
        help="Workload row-count multiplier (e.g. 0.1 for quick smoke check, 1.0 for full).",
    )
    parser.add_argument(
        "--no-memory",
        action="store_true",
        help="Skip the separate tracemalloc peak-memory measurement pass.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output instead of a Markdown table.",
    )
    args = parser.parse_args(argv)

    results = run_ingestion_benchmark_suite(
        repeats=args.repeats,
        scale=args.scale,
        measure_memory=not args.no_memory,
    )

    if args.json:
        payload = [
            {
                "workload_id": wl_id,
                "description": desc,
                "metrics": metrics.model_dump(),
            }
            for wl_id, desc, metrics in results
        ]
        print(json.dumps(payload, indent=2))
        return 0

    header = (
        "| Workload | Rows x Cols | Size (KiB) | Parse (ms) | Infer (ms) | "
        "SQLite Load (ms) | Profile (ms) | Total (ms) | Rows/s | SQL Queries | Peak Mem (MiB) |"
    )
    sep = "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    print(header)
    print(sep)
    for wl_id, _desc, m in results:
        size_kib = m.input_bytes / 1024.0
        peak_str = f"{m.peak_memory_mib:.2f}" if m.peak_memory_mib is not None else "n/a"
        print(
            f"| `{wl_id}` | {m.total_rows:,} x {m.total_columns} | {size_kib:,.1f} | "
            f"{m.decode_parse_ms:.1f} | {m.type_inference_ms:.1f} | {m.sqlite_load_ms:.1f} | "
            f"{m.catalog_profile_ms:.1f} | **{m.total_ms:.1f}** | {m.rows_per_second:,.0f} | "
            f"{m.sqlite_query_count} | {peak_str} |"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
