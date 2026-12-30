"""Frozen Pydantic v2 data models for LabBoard's Schema-on-Read catalog and organization."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SourceFormat = Literal["csv", "tsv", "xlsx", "json"]
LogicalType = Literal[
    "integer",
    "float",
    "boolean",
    "temporal",
    "identifier",
    "categorical",
    "text",
    "json_nested",
]
DashboardRole = Literal["identifier", "dimension", "measure", "temporal", "metadata"]
CardinalityKind = Literal["1:1", "N:1", "1:N", "M:N", "empty"]
DashboardModuleKind = Literal["pairwise_association", "attribute_distribution"]
AssocGraphMode = Literal["grouped", "scatter", "temporal", "categorical", "pca"]
AssocErrorMode = Literal["ci95", "sd", "sem", "violin_box"]
DistributionViewMode = Literal["hist", "ecdf"]

MAX_DASHBOARD_MODULES = 4

_FROZEN_CONFIG = ConfigDict(frozen=True, extra="forbid")


class UnitHint(BaseModel):
    """Detected or declared unit metadata for an attribute (never converted silently)."""

    model_config = _FROZEN_CONFIG

    raw_unit: str | None = None
    normalized_unit: str | None = None
    source: Literal["header", "sidecar", "user", "none"] = "none"


class NumericSummary(BaseModel):
    """Distribution summary statistics computed over non-null numeric values."""

    model_config = _FROZEN_CONFIG

    min: float
    p25: float
    median: float
    mean: float
    p75: float
    max: float
    stddev: float


class ValueFrequency(BaseModel):
    """Observed frequency of a non-null distinct value."""

    model_config = _FROZEN_CONFIG

    value: str
    count: int
    ratio: float


class AttributeProfile(BaseModel):
    """Profiled metadata and statistics for a single dataset or view column."""

    model_config = _FROZEN_CONFIG

    attribute_id: str
    dataset_id: str
    original_name: str
    column_name: str
    sqlite_type: Literal["INTEGER", "REAL", "TEXT"]
    logical_type: LogicalType
    role: DashboardRole
    unit_hint: UnitHint = Field(default_factory=UnitHint)
    description: str | None = None
    n_total: int
    n_non_null: int
    n_null: int
    n_zero: int
    n_distinct: int
    null_ratio: float
    uniqueness_ratio: float
    is_candidate_key: bool
    is_discrete_groupable: bool = False
    is_temporal_axis: bool = False
    numeric_summary: NumericSummary | None = None
    n_censored: int = 0
    censored_numeric_summary: NumericSummary | None = None
    top_values: tuple[ValueFrequency, ...] = ()
    coercion_warnings: tuple[str, ...] = ()


class DatasetRecord(BaseModel):
    """Registered immutable dataset metadata stored in the SQLite catalog."""

    model_config = _FROZEN_CONFIG

    dataset_id: str
    name: str
    source_path: str
    source_format: SourceFormat
    sheet_name: str | None = None
    sha256: str
    ingested_at: str
    table_name: str
    row_count: int
    sidecar_metadata: dict[str, Any] = Field(default_factory=dict)
    attributes: tuple[AttributeProfile, ...]


class AttributeAlignmentItem(BaseModel):
    """Maps source attributes from multiple datasets onto one shared concept name."""

    model_config = _FROZEN_CONFIG

    concept_name: str
    sources: dict[str, str]
    role_override: DashboardRole | None = None
    allow_unit_mismatch: bool = False


class AlignmentSpec(BaseModel):
    """Declarative Schema-on-Read union alignment across heterogeneous datasets."""

    model_config = _FROZEN_CONFIG

    view_id: str
    title: str
    dataset_ids: tuple[str, ...]
    aligned_attributes: tuple[AttributeAlignmentItem, ...]
    include_unmapped_attributes: bool = True


class AlignmentCandidateSuggestion(BaseModel):
    """Heuristic recommendation for aligning two attributes across datasets."""

    model_config = _FROZEN_CONFIG

    left_dataset_id: str
    left_attribute: str
    right_dataset_id: str
    right_attribute: str
    suggested_concept_name: str
    similarity_score: float
    unit_compatible: bool
    rationale: tuple[str, ...]


class EntityLinkSpec(BaseModel):
    """Declarative entity link (join) specification between two catalog relations."""

    model_config = _FROZEN_CONFIG

    view_id: str
    title: str
    left_id: str
    right_id: str
    left_keys: tuple[str, ...]
    right_keys: tuple[str, ...]
    join_type: Literal["left", "inner"] = "left"
    normalize_keys: bool = False
    right_prefix: str | None = None
    allow_many_to_many: bool = False


class LinkDiagnostics(BaseModel):
    """Cardinality, coverage, and fan-out diagnostics for an entity link."""

    model_config = _FROZEN_CONFIG

    left_id: str
    right_id: str
    cardinality: CardinalityKind
    left_rows: int
    right_rows: int
    result_rows: int
    left_matched_rows: int
    left_unmatched_rows: int
    left_coverage_ratio: float
    right_distinct_keys: int
    right_matched_keys: int
    right_unmatched_keys: int
    sample_unmatched_left_keys: tuple[str, ...] = ()
    sample_unmatched_right_keys: tuple[str, ...] = ()
    fan_out_detected: bool
    warnings: tuple[str, ...] = ()
    left_null_key_rows: int = 0
    left_non_null_unmatched_rows: int = 0
    right_null_key_rows: int = 0
    row_multiplier: float = 1.0
    key_match_breakdown: dict[str, int] = Field(default_factory=dict)
    multiplicity_buckets: dict[str, int] = Field(default_factory=dict)


class LinkCandidateSuggestion(BaseModel):
    """Heuristic recommendation for linking two catalog relations on key columns."""

    model_config = _FROZEN_CONFIG

    left_id: str
    left_key: str
    right_id: str
    right_key: str
    exact_overlap_ratio: float
    normalized_overlap_ratio: float
    requires_normalization: bool
    estimated_cardinality: CardinalityKind
    rationale: tuple[str, ...]


class OrganizedViewDescriptor(BaseModel):
    """Dashboard-ready descriptor for a dataset, aligned union view, or entity-linked view."""

    model_config = _FROZEN_CONFIG

    target_id: str
    title: str
    kind: Literal["dataset", "aligned_union", "entity_link"]
    relation_name: str
    row_count: int
    source_dataset_ids: tuple[str, ...]
    identifiers: tuple[AttributeProfile, ...]
    dimensions: tuple[AttributeProfile, ...]
    measures: tuple[AttributeProfile, ...]
    temporals: tuple[AttributeProfile, ...]
    metadata_attributes: tuple[AttributeProfile, ...]
    attribute_coverage: dict[str, dict[str, float]]
    link_diagnostics: LinkDiagnostics | None = None
    warnings: tuple[str, ...] = ()


class IngestionMetrics(BaseModel):
    """Quantitative stage-latency, throughput, query, and memory metrics for an ingestion run."""

    model_config = _FROZEN_CONFIG

    dataset_ids: tuple[str, ...]
    source_name: str
    source_format: SourceFormat
    input_bytes: int
    total_rows: int
    total_columns: int
    total_cells: int
    decode_parse_ms: float
    type_inference_ms: float
    sqlite_load_ms: float
    catalog_profile_ms: float
    total_ms: float
    rows_per_second: float
    cells_per_second: float
    mib_per_second: float
    sqlite_query_count: int
    peak_memory_mib: float | None = None
    memory_amplification_ratio: float | None = None


class DashboardModuleSpec(BaseModel):
    """User-authored module definition packaged from [A] or [B] for [00] Dashboard."""

    model_config = _FROZEN_CONFIG

    kind: DashboardModuleKind
    target_id: str
    title: str | None = None
    notes: str = Field(default="", max_length=4000)
    assoc_mode: AssocGraphMode = "grouped"
    x_col: str = ""
    y_col: str = ""
    group_col: str = ""
    trend_model: str = "ols_linear"
    error_mode: AssocErrorMode = "ci95"
    show_overlay: bool = True
    log_x: bool = False
    log_y: bool = False
    show_residuals: bool = False
    show_density_grid: bool = False
    show_derivative: bool = False
    show_cat_heatmap: bool = False
    attribute_col: str = ""
    dist_mode: DistributionViewMode = "hist"


class DashboardModuleRecord(BaseModel):
    """Persisted [00] Dashboard module stored in the SQLite workspace catalog."""

    model_config = _FROZEN_CONFIG

    module_id: str
    position: int
    created_at: str
    kind: DashboardModuleKind
    target_id: str
    title: str
    notes: str = ""
    assoc_mode: AssocGraphMode = "grouped"
    x_col: str = ""
    y_col: str = ""
    group_col: str = ""
    trend_model: str = "ols_linear"
    error_mode: AssocErrorMode = "ci95"
    show_overlay: bool = True
    log_x: bool = False
    log_y: bool = False
    show_residuals: bool = False
    show_density_grid: bool = False
    show_derivative: bool = False
    show_cat_heatmap: bool = False
    attribute_col: str = ""
    dist_mode: DistributionViewMode = "hist"
