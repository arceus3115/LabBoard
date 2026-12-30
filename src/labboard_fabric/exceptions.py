"""Exception hierarchy for the LabBoard data-agnostic fabric."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from labboard_fabric.models import LinkDiagnostics


class FabricError(Exception):
    """Base error for all LabBoard fabric operations."""


class IngestionError(FabricError):
    """Raised when a source file or sidecar cannot be ingested safely."""


class CatalogNotFoundError(FabricError):
    """Raised when a dataset, view, or attribute cannot be resolved in the catalog."""


class SchemaAlignmentError(FabricError):
    """Raised when an explicit schema alignment specification is invalid."""


class UnitConflictError(SchemaAlignmentError):
    """Raised when aligned attributes have incompatible units without explicit override."""


class LinkIntegrityError(FabricError):
    """Raised when an entity link violates integrity constraints (e.g., M:N fan-out)."""

    def __init__(self, message: str, diagnostics: LinkDiagnostics) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics


class DashboardLimitError(FabricError):
    """Raised when adding a dashboard module exceeds the workspace module cap."""
