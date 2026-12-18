"""LabBoard data-agnostic ingestion and Schema-on-Read SQLite catalog package."""

from __future__ import annotations

from labboard_fabric.catalog import FabricCatalog, quote_ident
from labboard_fabric.exceptions import (
    CatalogNotFoundError,
    FabricError,
    IngestionError,
    LinkIntegrityError,
    SchemaAlignmentError,
    UnitConflictError,
)
from labboard_fabric.ingest import ParsedColumn, ParsedDataset, ingest_file
from labboard_fabric.models import (
    AlignmentCandidateSuggestion,
    AlignmentSpec,
    AttributeAlignmentItem,
    AttributeProfile,
    CardinalityKind,
    DashboardRole,
    DatasetRecord,
    EntityLinkSpec,
    LinkCandidateSuggestion,
    LinkDiagnostics,
    LogicalType,
    NumericSummary,
    OrganizedViewDescriptor,
    SourceFormat,
    UnitHint,
    ValueFrequency,
)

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
    "IngestionError",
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
    "ingest_file",
    "quote_ident",
]
