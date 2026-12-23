"""High-level ergonomic workspace facade over LabBoard's Schema-on-Read catalog and views."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from labboard_fabric.catalog import FabricCatalog
from labboard_fabric.ingest import MAX_DECOMPRESSED_BYTES
from labboard_fabric.models import (
    AlignmentCandidateSuggestion,
    AlignmentSpec,
    DatasetRecord,
    EntityLinkSpec,
    IngestionMetrics,
    LinkCandidateSuggestion,
    LinkDiagnostics,
    OrganizedViewDescriptor,
    SourceFormat,
)
from labboard_fabric.organize import (
    MAX_MN_MATERIALIZED_ROWS,
    auto_align_datasets,
    compute_entity_overlap_upset,
    create_aligned_view,
    create_auto_linked_view,
    create_linked_view,
    describe_for_dashboard,
    plan_alignment,
    plan_entity_link,
    preview_entity_link,
    suggest_attribute_alignments,
    suggest_entity_links,
)


class FabricWorkspace:
    """User-facing facade combining dataset ingestion, alignment, linking, and dashboard reads."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self._catalog = FabricCatalog(db_path)
        self._metrics_history: list[IngestionMetrics] = []

    @property
    def catalog(self) -> FabricCatalog:
        """Return the underlying FabricCatalog instance."""
        return self._catalog

    @property
    def ingestion_metrics_history(self) -> tuple[IngestionMetrics, ...]:
        """Return recorded ingestion performance metrics in chronological order."""
        return tuple(self._metrics_history)

    def close(self) -> None:
        """Close the underlying SQLite catalog connection."""
        self._catalog.close()

    def __enter__(self) -> FabricWorkspace:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def add_dataset_with_metrics(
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
        """Ingest and register dataset(s) from a file, returning records and telemetry."""
        records, metrics = self._catalog.register_file_with_metrics(
            path,
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_path=sidecar_path,
            max_decompressed_bytes=max_decompressed_bytes,
            measure_memory=measure_memory,
        )
        self._metrics_history.append(metrics)
        return records, metrics

    def add_dataset(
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
        """Ingest and register one or more datasets from a source file."""
        records, _ = self.add_dataset_with_metrics(
            path,
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_path=sidecar_path,
            max_decompressed_bytes=max_decompressed_bytes,
        )
        return records

    def add_dataset_bytes_with_metrics(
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
        measure_memory: bool = False,
    ) -> tuple[list[DatasetRecord], IngestionMetrics]:
        """Ingest and register dataset(s) from in-memory bytes, returning records and metrics."""
        records, metrics = self._catalog.register_bytes_with_metrics(
            raw_bytes,
            source_name=source_name,
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_data=sidecar_data,
            max_decompressed_bytes=max_decompressed_bytes,
            measure_memory=measure_memory,
        )
        self._metrics_history.append(metrics)
        return records, metrics

    def add_dataset_bytes(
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
        """Ingest and register one or more datasets from raw payload bytes."""
        records, _ = self.add_dataset_bytes_with_metrics(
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

    def list_datasets(self) -> list[DatasetRecord]:
        """List all registered raw datasets in registration order."""
        return self._catalog.list_datasets()

    def get_dataset(self, dataset_id: str) -> DatasetRecord:
        """Fetch metadata and attribute profiles for a registered dataset."""
        return self._catalog.get_dataset(dataset_id)

    def list_views(self) -> list[OrganizedViewDescriptor]:
        """List all registered organized views in creation order."""
        return self._catalog.list_views()

    def get_view(self, view_id: str) -> OrganizedViewDescriptor:
        """Fetch the descriptor for a registered organized view."""
        return self._catalog.get_view_descriptor(view_id)

    def suggest_attribute_alignments(
        self,
        dataset_ids: Sequence[str],
        *,
        min_score: float = 0.35,
    ) -> list[AlignmentCandidateSuggestion]:
        """Return advisory cross-dataset attribute alignment suggestions."""
        return suggest_attribute_alignments(self._catalog, dataset_ids, min_score=min_score)

    def plan_alignment(
        self,
        dataset_ids: Sequence[str] | None = None,
        *,
        view_id: str | None = None,
        title: str | None = None,
        allow_unit_mismatch: bool = False,
        include_unmapped_attributes: bool = True,
        min_score: float = 0.45,
        replace_existing: bool = False,
    ) -> dict[str, Any]:
        """Plan a multi-dataset transitive vertical alignment with unit-conflict separation."""
        return plan_alignment(
            self._catalog,
            dataset_ids,
            view_id=view_id,
            title=title,
            allow_unit_mismatch=allow_unit_mismatch,
            include_unmapped_attributes=include_unmapped_attributes,
            min_score=min_score,
            replace_existing=replace_existing,
        )

    def auto_align_datasets(
        self,
        dataset_ids: Sequence[str] | None = None,
        *,
        view_id: str | None = None,
        title: str | None = None,
        allow_unit_mismatch: bool = False,
        include_unmapped_attributes: bool = True,
        min_score: float = 0.45,
        replace_existing: bool = False,
    ) -> OrganizedViewDescriptor:
        """Plan and materialize a multi-dataset aligned union view in one call."""
        return auto_align_datasets(
            self._catalog,
            dataset_ids,
            view_id=view_id,
            title=title,
            allow_unit_mismatch=allow_unit_mismatch,
            include_unmapped_attributes=include_unmapped_attributes,
            min_score=min_score,
            replace_existing=replace_existing,
        )

    def create_aligned_view(self, spec: AlignmentSpec) -> OrganizedViewDescriptor:
        """Create and register a non-destructive aligned union view across datasets."""
        return create_aligned_view(self._catalog, spec)

    def suggest_entity_links(
        self,
        target_ids: Sequence[str],
        *,
        min_overlap: float = 0.2,
    ) -> list[LinkCandidateSuggestion]:
        """Return advisory entity-link key candidates across datasets and views."""
        return suggest_entity_links(self._catalog, target_ids, min_overlap=min_overlap)

    def plan_entity_link(
        self,
        left_id: str,
        right_id: str,
        *,
        view_id: str | None = None,
        title: str | None = None,
        left_keys: Sequence[str] | None = None,
        right_keys: Sequence[str] | None = None,
        join_type: Literal["left", "inner"] = "left",
        allow_many_to_many: bool = False,
        replace_existing: bool = False,
    ) -> dict[str, Any]:
        """Plan an auto-preconditioned entity link across two datasets or views."""
        return plan_entity_link(
            self._catalog,
            left_id,
            right_id,
            view_id=view_id,
            title=title,
            left_keys=left_keys,
            right_keys=right_keys,
            join_type=join_type,
            allow_many_to_many=allow_many_to_many,
            replace_existing=replace_existing,
        )

    def create_auto_linked_view(
        self,
        left_id: str,
        right_id: str,
        *,
        view_id: str | None = None,
        title: str | None = None,
        left_keys: Sequence[str] | None = None,
        right_keys: Sequence[str] | None = None,
        join_type: Literal["left", "inner"] = "left",
        allow_many_to_many: bool = False,
        replace_existing: bool = False,
        canonicalize_keys: bool | None = None,
        right_prefix: str | None = None,
        max_mn_result_rows: int | None = MAX_MN_MATERIALIZED_ROWS,
    ) -> OrganizedViewDescriptor:
        """Plan and materialize an auto-preconditioned entity-linked view."""
        return create_auto_linked_view(
            self._catalog,
            left_id,
            right_id,
            view_id=view_id,
            title=title,
            left_keys=left_keys,
            right_keys=right_keys,
            join_type=join_type,
            allow_many_to_many=allow_many_to_many,
            replace_existing=replace_existing,
            canonicalize_keys=canonicalize_keys,
            right_prefix=right_prefix,
            max_mn_result_rows=max_mn_result_rows,
        )

    def preview_entity_link(self, spec: EntityLinkSpec) -> LinkDiagnostics:
        """Preview join cardinality, coverage, unmatched keys, and fan-out risk."""
        return preview_entity_link(self._catalog, spec)

    def create_linked_view(
        self,
        spec: EntityLinkSpec,
        *,
        max_mn_result_rows: int | None = MAX_MN_MATERIALIZED_ROWS,
    ) -> OrganizedViewDescriptor:
        """Create and register a non-destructive entity-linked view."""
        return create_linked_view(
            self._catalog,
            spec,
            max_mn_result_rows=max_mn_result_rows,
        )

    def compute_entity_overlap_upset(
        self,
        dataset_ids: Sequence[str] | None = None,
        max_datasets: int = 6,
    ) -> dict[str, Any]:
        """Return UpSet-style exclusive entity-ID overlap intersections across datasets."""
        return compute_entity_overlap_upset(
            self._catalog, dataset_ids=dataset_ids, max_datasets=max_datasets
        )

    def describe_for_dashboard(self, target_id: str) -> OrganizedViewDescriptor:
        """Return a uniform dashboard-readiness descriptor for any dataset or view."""
        return describe_for_dashboard(self._catalog, target_id)

    def query_rows(
        self,
        target_id: str,
        *,
        limit: int | None = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Query rows from any registered dataset or organized view."""
        return self._catalog.fetch_rows(target_id, limit=limit, offset=offset)
