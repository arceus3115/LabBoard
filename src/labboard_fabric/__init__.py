"""LabBoard data-agnostic ingestion and Schema-on-Read SQLite catalog package."""

from __future__ import annotations

from labboard_fabric.benchmarks import run_ingestion_benchmark_suite
from labboard_fabric.catalog import FabricCatalog, quote_ident
from labboard_fabric.exceptions import (
    CatalogNotFoundError,
    FabricError,
    IngestionError,
    LinkIntegrityError,
    SchemaAlignmentError,
    UnitConflictError,
)
from labboard_fabric.ingest import ParsedColumn, ParsedDataset, ingest_bytes, ingest_file
from labboard_fabric.models import (
    AlignmentCandidateSuggestion,
    AlignmentSpec,
    AttributeAlignmentItem,
    AttributeProfile,
    CardinalityKind,
    DashboardRole,
    DatasetRecord,
    EntityLinkSpec,
    IngestionMetrics,
    LinkCandidateSuggestion,
    LinkDiagnostics,
    LogicalType,
    NumericSummary,
    OrganizedViewDescriptor,
    SourceFormat,
    UnitHint,
    ValueFrequency,
)
from labboard_fabric.organize import (
    create_aligned_view,
    create_linked_view,
    describe_for_dashboard,
    preview_entity_link,
    suggest_attribute_alignments,
    suggest_entity_links,
)
from labboard_fabric.server import LabBoardMiddleware, create_server
from labboard_fabric.workspace import FabricWorkspace

__all__ = [
    "AlignmentCandidateSuggestion",
    "AlignmentSpec",
    "AttributeAlignmentItem",
    "AttributeProfile",
    "CardinalityKind",
    "CatalogNotFoundError",
    "DashboardRole",
    "DatasetRecord",
    "EntityLinkSpec",
    "FabricCatalog",
    "FabricError",
    "FabricWorkspace",
    "IngestionError",
    "IngestionMetrics",
    "LabBoardMiddleware",
    "LinkCandidateSuggestion",
    "LinkDiagnostics",
    "LinkIntegrityError",
    "LogicalType",
    "NumericSummary",
    "OrganizedViewDescriptor",
    "ParsedColumn",
    "ParsedDataset",
    "SchemaAlignmentError",
    "SourceFormat",
    "UnitConflictError",
    "UnitHint",
    "ValueFrequency",
    "create_aligned_view",
    "create_linked_view",
    "create_server",
    "describe_for_dashboard",
    "ingest_bytes",
    "ingest_file",
    "preview_entity_link",
    "quote_ident",
    "run_ingestion_benchmark_suite",
    "suggest_attribute_alignments",
    "suggest_entity_links",
]
