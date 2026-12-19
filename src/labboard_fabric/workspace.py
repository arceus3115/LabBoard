"""High-level ergonomic workspace facade over LabBoard's Schema-on-Read catalog and views."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from labboard_fabric.catalog import FabricCatalog
from labboard_fabric.models import (
    AlignmentCandidateSuggestion,
    AlignmentSpec,
    DatasetRecord,
    EntityLinkSpec,
    LinkCandidateSuggestion,
    LinkDiagnostics,
    OrganizedViewDescriptor,
    SourceFormat,
)
from labboard_fabric.organize import (
    create_aligned_view,
    create_linked_view,
    describe_for_dashboard,
    preview_entity_link,
    suggest_attribute_alignments,
    suggest_entity_links,
)


class FabricWorkspace:
    """User-facing facade combining dataset ingestion, alignment, linking, and dashboard reads."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self._catalog = FabricCatalog(db_path)

    @property
    def catalog(self) -> FabricCatalog:
        """Return the underlying FabricCatalog instance."""
        return self._catalog

    def close(self) -> None:
        """Close the underlying SQLite catalog connection."""
        self._catalog.close()

    def __enter__(self) -> FabricWorkspace:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def add_dataset(
        self,
        path: Path | str,
        *,
        name: str | None = None,
        format_override: SourceFormat | None = None,
        sheet_name: str | None = None,
        all_sheets: bool = False,
        sidecar_path: Path | str | None = None,
    ) -> list[DatasetRecord]:
        """Ingest and register one or more datasets from a source file."""
        return self._catalog.register_file(
            path,
            name=name,
            format_override=format_override,
            sheet_name=sheet_name,
            all_sheets=all_sheets,
            sidecar_path=sidecar_path,
        )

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

    def preview_entity_link(self, spec: EntityLinkSpec) -> LinkDiagnostics:
        """Preview join cardinality, coverage, unmatched keys, and fan-out risk."""
        return preview_entity_link(self._catalog, spec)

    def create_linked_view(self, spec: EntityLinkSpec) -> OrganizedViewDescriptor:
        """Create and register a non-destructive entity-linked view."""
        return create_linked_view(self._catalog, spec)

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
