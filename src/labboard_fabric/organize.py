"""Cross-dataset attribute alignment, entity linking, and dashboard readiness for LabBoard."""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from labboard_fabric.catalog import FabricCatalog, quote_ident
from labboard_fabric.exceptions import (
    CatalogNotFoundError,
    LinkIntegrityError,
    SchemaAlignmentError,
    UnitConflictError,
)
from labboard_fabric.ingest import extract_header_unit
from labboard_fabric.models import (
    AlignmentCandidateSuggestion,
    AlignmentSpec,
    AttributeProfile,
    CardinalityKind,
    DatasetRecord,
    EntityLinkSpec,
    LinkCandidateSuggestion,
    LinkDiagnostics,
    LogicalType,
    OrganizedViewDescriptor,
    UnitHint,
)

_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")
_IDENT_CLEAN_RE = re.compile(r"[^A-Za-z0-9_]+")
_INTERNAL_PREFIX = "_lb_"
_MAX_UNMATCHED_SAMPLES = 10


@dataclass(frozen=True)
class _TargetInfo:
    """Unified metadata view over a registered raw dataset or organized SQLite view."""

    target_id: str
    title: str
    kind: Literal["dataset", "aligned_union", "entity_link"]
    relation_name: str
    row_count: int
    source_dataset_ids: tuple[str, ...]
    attributes: tuple[AttributeProfile, ...]
    row_provenance_dataset_ids: tuple[str, ...]


def _quote_sql_string(value: str) -> str:
    if "\x00" in value:
        raise SchemaAlignmentError(f"SQL string literal contains NUL byte: {value!r}")
    return "'" + value.replace("'", "''") + "'"


def _validate_view_id(catalog: FabricCatalog, view_id: str) -> None:
    if not view_id or not view_id.strip() or "\x00" in view_id:
        raise SchemaAlignmentError(f"Invalid view_id: {view_id!r}")
    if view_id.startswith(_INTERNAL_PREFIX):
        raise SchemaAlignmentError(
            f"view_id '{view_id}' cannot use reserved prefix '{_INTERNAL_PREFIX}'."
        )
    row = catalog.connection.execute(
        'SELECT 1 FROM "_lb_datasets" WHERE "dataset_id" = ?',
        (view_id,),
    ).fetchone()
    if row is not None:
        raise SchemaAlignmentError(
            f"view_id '{view_id}' collides with an existing registered dataset_id."
        )


def _slugify_prefix(text: str) -> str:
    slug = _IDENT_CLEAN_RE.sub("_", text.strip()).strip("_").lower()
    return slug or "dataset"


def _partition_attributes(
    profiles: Sequence[AttributeProfile],
) -> tuple[
    tuple[AttributeProfile, ...],
    tuple[AttributeProfile, ...],
    tuple[AttributeProfile, ...],
    tuple[AttributeProfile, ...],
    tuple[AttributeProfile, ...],
]:
    identifiers = tuple(p for p in profiles if p.role == "identifier")
    dimensions = tuple(p for p in profiles if p.role == "dimension")
    measures = tuple(p for p in profiles if p.role == "measure")
    temporals = tuple(p for p in profiles if p.role == "temporal")
    metadata = tuple(p for p in profiles if p.role == "metadata")
    return identifiers, dimensions, measures, temporals, metadata


def _all_descriptor_attributes(
    catalog: FabricCatalog,
    descriptor: OrganizedViewDescriptor,
) -> tuple[AttributeProfile, ...]:
    by_col: dict[str, AttributeProfile] = {}
    for bucket in (
        descriptor.identifiers,
        descriptor.dimensions,
        descriptor.measures,
        descriptor.temporals,
        descriptor.metadata_attributes,
    ):
        for attr in bucket:
            by_col[attr.column_name] = attr

    pragma_rows = catalog.connection.execute(
        f"PRAGMA table_info({quote_ident(descriptor.relation_name)})"
    ).fetchall()
    ordered: list[AttributeProfile] = []
    seen: set[str] = set()
    for row in pragma_rows:
        col_name = str(row["name"])
        if col_name in by_col and col_name not in seen:
            ordered.append(by_col[col_name])
            seen.add(col_name)
    for attr in by_col.values():
        if attr.column_name not in seen:
            ordered.append(attr)
    return tuple(ordered)


def _resolve_target(catalog: FabricCatalog, target_id: str) -> _TargetInfo:
    try:
        ds = catalog.get_dataset(target_id)
    except CatalogNotFoundError:
        ds = None

    if ds is not None:
        return _TargetInfo(
            target_id=ds.dataset_id,
            title=ds.name,
            kind="dataset",
            relation_name=ds.table_name,
            row_count=ds.row_count,
            source_dataset_ids=(ds.dataset_id,),
            attributes=ds.attributes,
            row_provenance_dataset_ids=(ds.dataset_id,),
        )

    view_desc = catalog.get_view_descriptor(target_id)
    attrs = _all_descriptor_attributes(catalog, view_desc)
    # Determine which source_dataset_ids appear as row-level provenance (_lb_dataset_id).
    prov_ids = tuple(
        dict.fromkeys(
            ds_id for col_cov in view_desc.attribute_coverage.values() for ds_id in col_cov
        )
    )
    if not prov_ids:
        prov_ids = view_desc.source_dataset_ids
    return _TargetInfo(
        target_id=view_desc.target_id,
        title=view_desc.title,
        kind=view_desc.kind,
        relation_name=view_desc.relation_name,
        row_count=view_desc.row_count,
        source_dataset_ids=view_desc.source_dataset_ids,
        attributes=attrs,
        row_provenance_dataset_ids=prov_ids,
    )


def _resolve_target_attribute(target: _TargetInfo, attr_ref: str) -> AttributeProfile:
    for attr in target.attributes:
        if attr.column_name == attr_ref:
            return attr
    for attr in target.attributes:
        if attr.original_name == attr_ref:
            return attr
    lowered = attr_ref.lower()
    ci_matches = [
        attr
        for attr in target.attributes
        if attr.column_name.lower() == lowered or attr.original_name.lower() == lowered
    ]
    if len(ci_matches) == 1:
        return ci_matches[0]
    raise CatalogNotFoundError(f"Attribute '{attr_ref}' not found in target '{target.target_id}'.")


def _relation_internal_columns(catalog: FabricCatalog, relation_name: str) -> list[str]:
    pragma_rows = catalog.connection.execute(
        f"PRAGMA table_info({quote_ident(relation_name)})"
    ).fetchall()
    return [
        str(row["name"]) for row in pragma_rows if str(row["name"]).startswith(_INTERNAL_PREFIX)
    ]


def _compute_per_dataset_coverage(
    catalog: FabricCatalog,
    relation_name: str,
    column_names: Sequence[str],
    dataset_ids: Sequence[str],
) -> dict[str, dict[str, float]]:
    coverage: dict[str, dict[str, float]] = {
        col: {ds_id: 0.0 for ds_id in dataset_ids} for col in column_names
    }
    if not column_names or not dataset_ids:
        return coverage

    quoted_rel = quote_ident(relation_name)
    count_exprs = ", ".join(
        f"COUNT({quote_ident(col)}) AS {quote_ident(f'c_{idx}')}"
        for idx, col in enumerate(column_names)
    )
    query = (
        f'SELECT "_lb_dataset_id" AS ds_id, COUNT(*) AS total_rows, {count_exprs} '  # noqa: S608
        f'FROM {quoted_rel} GROUP BY "_lb_dataset_id"'
    )
    rows = catalog.connection.execute(query).fetchall()
    for row in rows:
        ds_id = str(row["ds_id"])
        total_rows = int(row["total_rows"])
        if ds_id not in dataset_ids or total_rows <= 0:
            continue
        for idx, col in enumerate(column_names):
            non_null = int(row[f"c_{idx}"])
            coverage[col][ds_id] = max(0.0, min(1.0, non_null / total_rows))
    return coverage


def _tokenize_attribute_name(original_name: str) -> list[str]:
    base_name, _ = extract_header_unit(original_name)
    split_camel = _CAMEL_BOUNDARY_RE.sub(" ", base_name)
    tokens = [tok for tok in _TOKEN_SPLIT_RE.split(split_camel.lower()) if tok]
    if not tokens:
        tokens = [tok for tok in _TOKEN_SPLIT_RE.split(original_name.lower()) if tok]
    return tokens


def _logical_type_compatibility(left: LogicalType, right: LogicalType) -> float:
    if left == right:
        return 1.0
    pair = frozenset((left, right))
    if pair == frozenset(("integer", "float")):
        return 0.9
    if pair == frozenset(("categorical", "text")):
        return 0.7
    if pair == frozenset(("identifier", "text")):
        return 0.5
    if pair == frozenset(("identifier", "integer")):
        return 0.4
    return 0.0


def _token_pair_similarity(tok_a: str, tok_b: str) -> float:
    if tok_a == tok_b:
        return 1.0
    if min(len(tok_a), len(tok_b)) < 3:
        return 0.0
    if tok_a.startswith(tok_b) or tok_b.startswith(tok_a):
        return 0.85
    return difflib.SequenceMatcher(None, tok_a, tok_b).ratio()


def _name_similarity(tokens_a: list[str], tokens_b: list[str]) -> float:
    if not tokens_a or not tokens_b:
        return 0.0
    norm_a = " ".join(tokens_a)
    norm_b = " ".join(tokens_b)
    if norm_a == norm_b:
        return 1.0

    set_a = set(tokens_a)
    set_b = set(tokens_b)
    jaccard = len(set_a & set_b) / len(set_a | set_b)

    avg_a_to_b = sum(max(_token_pair_similarity(a, b) for b in tokens_b) for a in tokens_a) / len(
        tokens_a
    )
    avg_b_to_a = sum(max(_token_pair_similarity(b, a) for a in tokens_a) for b in tokens_b) / len(
        tokens_b
    )
    soft_token_sim = 0.5 * (avg_a_to_b + avg_b_to_a)
    char_sim = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()

    return max(jaccard, 0.5 * char_sim + 0.5 * soft_token_sim)


def _suggest_concept_name(tokens_a: list[str], tokens_b: list[str]) -> str:
    if tokens_a == tokens_b and tokens_a:
        return "_".join(tokens_a)
    set_a = set(tokens_a)
    set_b = set(tokens_b)
    if set_a and set_a < set_b:
        return "_".join(tokens_a)
    if set_b and set_b < set_a:
        return "_".join(tokens_b)
    cand_a = "_".join(tokens_a) or "concept"
    cand_b = "_".join(tokens_b) or "concept"
    return cand_a if (len(cand_a), cand_a) <= (len(cand_b), cand_b) else cand_b


def suggest_attribute_alignments(
    catalog: FabricCatalog,
    dataset_ids: Sequence[str],
    *,
    min_score: float = 0.35,
) -> list[AlignmentCandidateSuggestion]:
    """Return advisory cross-dataset attribute alignment suggestions without mutating catalog."""
    unique_ids = list(dict.fromkeys(dataset_ids))
    datasets: list[DatasetRecord] = [catalog.get_dataset(ds_id) for ds_id in unique_ids]
    if len(datasets) < 2:
        return []

    suggestions: list[AlignmentCandidateSuggestion] = []
    for i in range(len(datasets)):
        ds_left = datasets[i]
        for j in range(i + 1, len(datasets)):
            ds_right = datasets[j]
            for attr_left in ds_left.attributes:
                tokens_left = _tokenize_attribute_name(attr_left.original_name)
                for attr_right in ds_right.attributes:
                    type_compat = _logical_type_compatibility(
                        attr_left.logical_type, attr_right.logical_type
                    )
                    if type_compat <= 0.0:
                        continue

                    tokens_right = _tokenize_attribute_name(attr_right.original_name)
                    name_sim = _name_similarity(tokens_left, tokens_right)
                    if name_sim < 0.20:
                        continue

                    unit_left = attr_left.unit_hint.normalized_unit
                    unit_right = attr_right.unit_hint.normalized_unit
                    rationale: list[str] = [
                        f"Name similarity={name_sim:.2f}",
                        f"Logical types compatible ({attr_left.logical_type} vs "
                        f"{attr_right.logical_type})",
                    ]
                    unit_compatible = True
                    unit_adj = 0.0
                    if unit_left and unit_right:
                        if unit_left == unit_right:
                            unit_adj = 0.10
                            rationale.append(f"Matching unit '{unit_left}'")
                        else:
                            unit_compatible = False
                            unit_adj = -0.10
                            rationale.append(
                                f"Unit mismatch: '{unit_left}' vs '{unit_right}' "
                                "(requires review or allow_unit_mismatch=True)"
                            )
                    elif unit_left or unit_right:
                        declared = unit_left or unit_right
                        rationale.append(f"Unit '{declared}' declared on only one dataset")

                    if name_sim == 1.0 and type_compat == 1.0 and unit_compatible:
                        score = 1.0
                    else:
                        score = max(
                            0.0,
                            min(1.0, 0.70 * name_sim + 0.25 * type_compat + unit_adj),
                        )
                    score = round(score, 4)

                    if score < min_score:
                        continue

                    suggestions.append(
                        AlignmentCandidateSuggestion(
                            left_dataset_id=ds_left.dataset_id,
                            left_attribute=attr_left.column_name,
                            right_dataset_id=ds_right.dataset_id,
                            right_attribute=attr_right.column_name,
                            suggested_concept_name=_suggest_concept_name(tokens_left, tokens_right),
                            similarity_score=score,
                            unit_compatible=unit_compatible,
                            rationale=tuple(rationale),
                        )
                    )

    suggestions.sort(
        key=lambda s: (
            -s.similarity_score,
            s.left_dataset_id,
            s.left_attribute,
            s.right_dataset_id,
            s.right_attribute,
        )
    )
    return suggestions


def _unify_sqlite_type(attrs: Sequence[AttributeProfile]) -> Literal["INTEGER", "REAL", "TEXT"]:
    types = {a.sqlite_type for a in attrs}
    if types == {"INTEGER"}:
        return "INTEGER"
    if types.issubset({"INTEGER", "REAL"}):
        return "REAL"
    return "TEXT"


def _unify_logical_type(attrs: Sequence[AttributeProfile]) -> LogicalType | None:
    logicals = {a.logical_type for a in attrs}
    if len(logicals) == 1:
        return next(iter(logicals))
    if logicals == {"integer", "float"}:
        return "float"
    return None


def create_aligned_view(
    catalog: FabricCatalog,
    spec: AlignmentSpec,
) -> OrganizedViewDescriptor:
    """Create and register a non-destructive Schema-on-Read UNION ALL aligned view."""
    _validate_view_id(catalog, spec.view_id)

    if not spec.dataset_ids:
        raise SchemaAlignmentError("AlignmentSpec.dataset_ids must not be empty.")
    if len(set(spec.dataset_ids)) != len(spec.dataset_ids):
        raise SchemaAlignmentError("AlignmentSpec.dataset_ids must not contain duplicates.")

    datasets_by_id: dict[str, DatasetRecord] = {
        ds_id: catalog.get_dataset(ds_id) for ds_id in spec.dataset_ids
    }
    allowed_ds_ids = set(spec.dataset_ids)

    seen_concepts_lower: set[str] = set()
    mapped_cols_by_ds: dict[str, set[str]] = {ds_id: set() for ds_id in spec.dataset_ids}
    resolved_items: list[tuple[Any, dict[str, AttributeProfile], UnitHint]] = []
    view_warnings: list[str] = []

    for item in spec.aligned_attributes:
        concept = item.concept_name.strip()
        if not concept or "\x00" in concept:
            raise SchemaAlignmentError(f"Invalid concept_name: {item.concept_name!r}")
        if concept != item.concept_name:
            raise SchemaAlignmentError(
                f"concept_name '{item.concept_name}' must not have leading/trailing whitespace."
            )
        if concept.startswith(_INTERNAL_PREFIX):
            raise SchemaAlignmentError(
                f"concept_name '{concept}' cannot use reserved prefix '{_INTERNAL_PREFIX}'."
            )
        concept_lower = concept.lower()
        if concept_lower in seen_concepts_lower:
            raise SchemaAlignmentError(f"Duplicate concept_name '{concept}' in AlignmentSpec.")
        seen_concepts_lower.add(concept_lower)

        if not item.sources:
            raise SchemaAlignmentError(
                f"AttributeAlignmentItem '{concept}' must map at least one dataset source."
            )

        resolved_sources: dict[str, AttributeProfile] = {}
        for ds_id, attr_ref in item.sources.items():
            if ds_id not in allowed_ds_ids:
                raise SchemaAlignmentError(
                    f"Alignment item '{concept}' references dataset '{ds_id}' "
                    "which is not in AlignmentSpec.dataset_ids."
                )
            attr = catalog.resolve_attribute(datasets_by_id[ds_id], attr_ref)
            resolved_sources[ds_id] = attr
            mapped_cols_by_ds[ds_id].add(attr.column_name)

        # Unit-conflict guardrail: never silently convert units across datasets.
        non_empty_units: dict[str, UnitHint] = {
            ds_id: attr.unit_hint
            for ds_id, attr in resolved_sources.items()
            if attr.unit_hint.normalized_unit
        }
        distinct_units = sorted(
            {hint.normalized_unit for hint in non_empty_units.values() if hint.normalized_unit}
        )

        if len(distinct_units) > 1:
            details = ", ".join(
                f"{ds_id}.{resolved_sources[ds_id].column_name}="
                f"'{non_empty_units[ds_id].raw_unit}' ({non_empty_units[ds_id].normalized_unit})"
                for ds_id in spec.dataset_ids
                if ds_id in non_empty_units
            )
            if not item.allow_unit_mismatch:
                raise UnitConflictError(
                    f"Unit conflict for aligned concept '{concept}': {details}. "
                    "LabBoard never converts units silently; align compatible units or set "
                    "allow_unit_mismatch=True to override explicitly."
                )
            view_warnings.append(
                f"Unit mismatch explicitly allowed for '{concept}': {details}. "
                "Raw values are preserved without unit conversion."
            )
            resolved_unit = UnitHint(source="none")
        elif len(distinct_units) == 1:
            first_hint = next(iter(non_empty_units.values()))
            resolved_unit = first_hint
        else:
            resolved_unit = UnitHint(source="none")

        resolved_items.append((item, resolved_sources, resolved_unit))

    # Plan unmapped machine-exclusive columns when include_unmapped_attributes is True.
    unmapped_plan: list[tuple[str, str, AttributeProfile]] = []
    if spec.include_unmapped_attributes:
        unmapped_counts: dict[str, int] = {}
        for ds_id in spec.dataset_ids:
            ds = datasets_by_id[ds_id]
            for attr in ds.attributes:
                if attr.column_name not in mapped_cols_by_ds[ds_id]:
                    key = attr.column_name.lower()
                    unmapped_counts[key] = unmapped_counts.get(key, 0) + 1

        used_out_names_lower = set(seen_concepts_lower) | {
            "_lb_dataset_id",
            "_lb_dataset_name",
            "_lb_source_row",
        }
        for ds_id in spec.dataset_ids:
            ds = datasets_by_id[ds_id]
            ds_slug = _slugify_prefix(ds.name)
            for attr in ds.attributes:
                if attr.column_name in mapped_cols_by_ds[ds_id]:
                    continue
                col_lower = attr.column_name.lower()
                collides = (
                    col_lower in used_out_names_lower or unmapped_counts.get(col_lower, 0) > 1
                )
                if not collides:
                    out_name = attr.column_name
                else:
                    candidate = f"{ds_slug}__{attr.column_name}"
                    if candidate.lower() in used_out_names_lower:
                        candidate = f"{ds.dataset_id}__{attr.column_name}"
                    out_name = candidate
                    suffix = 2
                    while out_name.lower() in used_out_names_lower:
                        out_name = f"{candidate}_{suffix}"
                        suffix += 1
                used_out_names_lower.add(out_name.lower())
                unmapped_plan.append((out_name, ds_id, attr))

    if not resolved_items and not unmapped_plan:
        raise SchemaAlignmentError(
            "AlignmentSpec must include at least one aligned or unmapped attribute."
        )

    # Build non-destructive UNION ALL view SQL.
    relation_name = f"view__{spec.view_id}"
    quoted_view = quote_ident(relation_name)

    branches: list[str] = []
    for ds_id in spec.dataset_ids:
        ds = datasets_by_id[ds_id]
        select_exprs: list[str] = [
            '"_lb_dataset_id"',
            f'{_quote_sql_string(ds.name)} AS "_lb_dataset_name"',
            '"_lb_source_row"',
        ]
        for item, resolved_sources, _ in resolved_items:
            if ds_id in resolved_sources:
                src_col = resolved_sources[ds_id].column_name
                select_exprs.append(f"{quote_ident(src_col)} AS {quote_ident(item.concept_name)}")
            else:
                select_exprs.append(f"NULL AS {quote_ident(item.concept_name)}")

        for out_name, owner_ds_id, attr in unmapped_plan:
            if owner_ds_id == ds_id:
                select_exprs.append(f"{quote_ident(attr.column_name)} AS {quote_ident(out_name)}")
            else:
                select_exprs.append(f"NULL AS {quote_ident(out_name)}")

        branch_sql = f"SELECT {', '.join(select_exprs)} FROM {quote_ident(ds.table_name)}"  # noqa: S608
        branches.append(branch_sql)

    create_sql = f"CREATE VIEW {quoted_view} AS\n" + "\nUNION ALL\n".join(branches)
    with catalog.connection:
        catalog.connection.execute(f"DROP VIEW IF EXISTS {quoted_view}")
        catalog.connection.execute(create_sql)

    # Profile aligned and unmapped output columns via FabricCatalog.
    column_specs: list[dict[str, Any]] = []
    for item, resolved_sources, resolved_unit in resolved_items:
        src_attrs = [
            resolved_sources[ds_id] for ds_id in spec.dataset_ids if ds_id in resolved_sources
        ]
        descriptions = list(dict.fromkeys(a.description for a in src_attrs if a.description))
        warnings = tuple(dict.fromkeys(w for a in src_attrs for w in a.coercion_warnings))
        column_specs.append(
            {
                "column_name": item.concept_name,
                "original_name": item.concept_name,
                "sqlite_type": _unify_sqlite_type(src_attrs),
                "logical_type": _unify_logical_type(src_attrs),
                "unit_hint": resolved_unit,
                "description": "; ".join(descriptions) if descriptions else None,
                "role_override": item.role_override,
                "coercion_warnings": warnings,
            }
        )

    for out_name, _, attr in unmapped_plan:
        column_specs.append(
            {
                "column_name": out_name,
                "original_name": attr.original_name,
                "sqlite_type": attr.sqlite_type,
                "logical_type": attr.logical_type,
                "unit_hint": attr.unit_hint,
                "description": attr.description,
                "coercion_warnings": attr.coercion_warnings,
            }
        )

    profiles = catalog.profile_relation_columns(relation_name, spec.view_id, column_specs)
    output_col_names = [p.column_name for p in profiles]
    attribute_coverage = _compute_per_dataset_coverage(
        catalog, relation_name, output_col_names, spec.dataset_ids
    )
    row_count_row = catalog.connection.execute(
        f"SELECT COUNT(*) AS cnt FROM {quoted_view}"  # noqa: S608
    ).fetchone()
    row_count = int(row_count_row["cnt"]) if row_count_row is not None else 0

    identifiers, dimensions, measures, temporals, metadata_attributes = _partition_attributes(
        profiles
    )
    descriptor = OrganizedViewDescriptor(
        target_id=spec.view_id,
        title=spec.title,
        kind="aligned_union",
        relation_name=relation_name,
        row_count=row_count,
        source_dataset_ids=spec.dataset_ids,
        identifiers=identifiers,
        dimensions=dimensions,
        measures=measures,
        temporals=temporals,
        metadata_attributes=metadata_attributes,
        attribute_coverage=attribute_coverage,
        link_diagnostics=None,
        warnings=tuple(view_warnings),
    )
    catalog.register_view(spec.view_id, "aligned_union", relation_name, descriptor, create_sql)
    return descriptor


def _classify_cardinality(
    left_counts: dict[Any, int],
    right_counts: dict[Any, int],
    matched_keys: set[Any],
) -> CardinalityKind:
    if not matched_keys:
        return "empty"
    left_multi = any(left_counts[k] > 1 for k in matched_keys)
    right_multi = any(right_counts[k] > 1 for k in matched_keys)
    if left_multi and right_multi:
        return "M:N"
    if left_multi:
        return "N:1"
    if right_multi:
        return "1:N"
    return "1:1"


def _is_candidate_link_attribute(attr: AttributeProfile) -> bool:
    if attr.n_non_null == 0:
        return False
    if attr.sqlite_type == "REAL":
        return False
    if attr.logical_type in ("float", "boolean", "json_nested", "temporal"):
        return False
    if attr.is_candidate_key or attr.role == "identifier" or attr.logical_type == "identifier":
        return True
    return attr.uniqueness_ratio >= 0.5 and attr.logical_type in ("integer", "categorical", "text")


def _fetch_single_key_counts(
    catalog: FabricCatalog,
    relation_name: str,
    column_name: str,
) -> tuple[dict[str, int], dict[str, int]]:
    quoted_rel = quote_ident(relation_name)
    quoted_col = quote_ident(column_name)
    query = (
        f"SELECT CAST({quoted_col} AS TEXT) AS k, COUNT(*) AS cnt "  # noqa: S608
        f"FROM {quoted_rel} WHERE {quoted_col} IS NOT NULL GROUP BY k"
    )
    exact_counts: dict[str, int] = {}
    norm_counts: dict[str, int] = {}
    for row in catalog.connection.execute(query).fetchall():
        key = str(row["k"])
        cnt = int(row["cnt"])
        exact_counts[key] = exact_counts.get(key, 0) + cnt
        norm_key = key.strip().lower()
        norm_counts[norm_key] = norm_counts.get(norm_key, 0) + cnt
    return exact_counts, norm_counts


def suggest_entity_links(
    catalog: FabricCatalog,
    target_ids: Sequence[str],
    *,
    min_overlap: float = 0.2,
) -> list[LinkCandidateSuggestion]:
    """Discover advisory join-key candidates across registered datasets and views."""
    unique_ids = list(dict.fromkeys(target_ids))
    targets = [_resolve_target(catalog, tid) for tid in unique_ids]
    if len(targets) < 2:
        return []

    candidate_cols: dict[str, list[AttributeProfile]] = {
        target.target_id: [a for a in target.attributes if _is_candidate_link_attribute(a)]
        for target in targets
    }
    key_counts_cache: dict[tuple[str, str], tuple[dict[str, int], dict[str, int]]] = {}
    for target in targets:
        for attr in candidate_cols[target.target_id]:
            key_counts_cache[(target.target_id, attr.column_name)] = _fetch_single_key_counts(
                catalog, target.relation_name, attr.column_name
            )

    suggestions: list[LinkCandidateSuggestion] = []
    for i in range(len(targets)):
        left_target = targets[i]
        for j in range(i + 1, len(targets)):
            right_target = targets[j]
            for left_attr in candidate_cols[left_target.target_id]:
                left_exact, left_norm = key_counts_cache[
                    (left_target.target_id, left_attr.column_name)
                ]
                if not left_exact:
                    continue
                for right_attr in candidate_cols[right_target.target_id]:
                    right_exact, right_norm = key_counts_cache[
                        (right_target.target_id, right_attr.column_name)
                    ]
                    if not right_exact:
                        continue

                    exact_inter = set(left_exact) & set(right_exact)
                    exact_denom = min(len(left_exact), len(right_exact))
                    exact_overlap = len(exact_inter) / exact_denom if exact_denom > 0 else 0.0

                    norm_inter = set(left_norm) & set(right_norm)
                    norm_denom = min(len(left_norm), len(right_norm))
                    norm_overlap = len(norm_inter) / norm_denom if norm_denom > 0 else 0.0

                    best_overlap = max(exact_overlap, norm_overlap)
                    if best_overlap < min_overlap:
                        continue

                    requires_norm = norm_overlap > exact_overlap
                    if requires_norm:
                        cardinality = _classify_cardinality(left_norm, right_norm, norm_inter)
                    else:
                        cardinality = _classify_cardinality(left_exact, right_exact, exact_inter)

                    rationale: list[str] = [
                        f"Exact key overlap={exact_overlap:.2f} ({len(exact_inter)}/{exact_denom})",
                        f"Normalized key overlap={norm_overlap:.2f} "
                        f"({len(norm_inter)}/{norm_denom})",
                        f"Estimated cardinality={cardinality}",
                    ]
                    if requires_norm:
                        rationale.append("Trim/lowercase normalization increases key match overlap")

                    suggestions.append(
                        LinkCandidateSuggestion(
                            left_id=left_target.target_id,
                            left_key=left_attr.column_name,
                            right_id=right_target.target_id,
                            right_key=right_attr.column_name,
                            exact_overlap_ratio=round(exact_overlap, 4),
                            normalized_overlap_ratio=round(norm_overlap, 4),
                            requires_normalization=requires_norm,
                            estimated_cardinality=cardinality,
                            rationale=tuple(rationale),
                        )
                    )

    suggestions.sort(
        key=lambda s: (
            -s.normalized_overlap_ratio,
            -s.exact_overlap_ratio,
            s.left_id,
            s.left_key,
            s.right_id,
            s.right_key,
        )
    )
    return suggestions


def _fetch_composite_key_counts(
    catalog: FabricCatalog,
    relation_name: str,
    key_columns: Sequence[str],
    *,
    normalize_keys: bool,
) -> tuple[int, dict[tuple[Any, ...], int], int]:
    quoted_rel = quote_ident(relation_name)
    total_row = catalog.connection.execute(
        f"SELECT COUNT(*) AS cnt FROM {quoted_rel}"  # noqa: S608
    ).fetchone()
    total_rows = int(total_row["cnt"]) if total_row is not None else 0

    if normalize_keys:
        key_exprs = [f"LOWER(TRIM(CAST({quote_ident(col)} AS TEXT)))" for col in key_columns]
    else:
        key_exprs = [quote_ident(col) for col in key_columns]

    select_parts = [f"{expr} AS {quote_ident(f'k_{idx}')}" for idx, expr in enumerate(key_exprs)]
    not_null_clause = " AND ".join(f"{quote_ident(col)} IS NOT NULL" for col in key_columns)
    group_clause = ", ".join(key_exprs)
    query = (
        f"SELECT {', '.join(select_parts)}, COUNT(*) AS cnt "  # noqa: S608
        f"FROM {quoted_rel} WHERE {not_null_clause} GROUP BY {group_clause}"
    )

    counts: dict[tuple[Any, ...], int] = {}
    non_null_rows = 0
    for row in catalog.connection.execute(query).fetchall():
        key_tuple = tuple(row[f"k_{idx}"] for idx in range(len(key_columns)))
        cnt = int(row["cnt"])
        counts[key_tuple] = counts.get(key_tuple, 0) + cnt
        non_null_rows += cnt

    null_rows = total_rows - non_null_rows
    return total_rows, counts, null_rows


def _format_key_sample(key_tuple: tuple[Any, ...]) -> str:
    if len(key_tuple) == 1:
        return str(key_tuple[0])
    return " | ".join(str(part) for part in key_tuple)


def preview_entity_link(
    catalog: FabricCatalog,
    spec: EntityLinkSpec,
) -> LinkDiagnostics:
    """Compute exact cardinality, coverage, unmatched keys, and fan-out diagnostics."""
    left_target = _resolve_target(catalog, spec.left_id)
    right_target = _resolve_target(catalog, spec.right_id)

    if not spec.left_keys or not spec.right_keys:
        raise SchemaAlignmentError("EntityLinkSpec.left_keys and right_keys must be non-empty.")
    if len(spec.left_keys) != len(spec.right_keys):
        raise SchemaAlignmentError(
            f"EntityLinkSpec key length mismatch: {len(spec.left_keys)} left_keys vs "
            f"{len(spec.right_keys)} right_keys."
        )

    left_key_attrs = [_resolve_target_attribute(left_target, k) for k in spec.left_keys]
    right_key_attrs = [_resolve_target_attribute(right_target, k) for k in spec.right_keys]

    left_rows, left_counts, left_null_rows = _fetch_composite_key_counts(
        catalog,
        left_target.relation_name,
        [a.column_name for a in left_key_attrs],
        normalize_keys=spec.normalize_keys,
    )
    right_rows, right_counts, right_null_rows = _fetch_composite_key_counts(
        catalog,
        right_target.relation_name,
        [a.column_name for a in right_key_attrs],
        normalize_keys=spec.normalize_keys,
    )

    matched_keys = set(left_counts) & set(right_counts)
    unmatched_left_keys = set(left_counts) - matched_keys
    unmatched_right_keys = set(right_counts) - matched_keys

    left_matched_rows = sum(left_counts[k] for k in matched_keys)
    left_unmatched_rows = left_rows - left_matched_rows
    left_coverage_ratio = (left_matched_rows / left_rows) if left_rows > 0 else 0.0

    matched_result_rows = sum(left_counts[k] * right_counts[k] for k in matched_keys)
    if spec.join_type == "left":
        result_rows = matched_result_rows + left_unmatched_rows
    else:
        result_rows = matched_result_rows

    cardinality = _classify_cardinality(left_counts, right_counts, matched_keys)
    fan_out_detected = cardinality == "M:N" or result_rows > left_rows

    right_distinct_keys = len(right_counts)
    right_matched_keys = len(matched_keys)
    right_unmatched_keys = len(unmatched_right_keys)

    sample_unmatched_left = tuple(
        sorted(_format_key_sample(k) for k in unmatched_left_keys)[:_MAX_UNMATCHED_SAMPLES]
    )
    sample_unmatched_right = tuple(
        sorted(_format_key_sample(k) for k in unmatched_right_keys)[:_MAX_UNMATCHED_SAMPLES]
    )

    warnings: list[str] = []
    if cardinality == "empty":
        warnings.append(f"No matching keys found between '{spec.left_id}' and '{spec.right_id}'.")
    if cardinality == "M:N":
        warnings.append(
            f"Many-to-many (M:N) join detected between '{spec.left_id}' and '{spec.right_id}': "
            f"{left_rows} left row(s) expand to {result_rows} result row(s)."
        )
    elif fan_out_detected:
        warnings.append(
            f"Row fan-out detected ({cardinality}): {left_rows} left row(s) expand to "
            f"{result_rows} result row(s) when linking '{spec.left_id}' to '{spec.right_id}'."
        )
    if left_unmatched_rows > 0:
        warnings.append(
            f"{left_unmatched_rows} of {left_rows} left row(s) in '{spec.left_id}' "
            f"had no match in '{spec.right_id}'."
        )
    if right_unmatched_keys > 0:
        warnings.append(
            f"{right_unmatched_keys} of {right_distinct_keys} distinct key(s) in "
            f"'{spec.right_id}' were unmatched."
        )
    if left_null_rows > 0:
        warnings.append(f"{left_null_rows} row(s) in '{spec.left_id}' have NULL join key(s).")
    if right_null_rows > 0:
        warnings.append(f"{right_null_rows} row(s) in '{spec.right_id}' have NULL join key(s).")

    return LinkDiagnostics(
        left_id=spec.left_id,
        right_id=spec.right_id,
        cardinality=cardinality,
        left_rows=left_rows,
        right_rows=right_rows,
        result_rows=result_rows,
        left_matched_rows=left_matched_rows,
        left_unmatched_rows=left_unmatched_rows,
        left_coverage_ratio=left_coverage_ratio,
        right_distinct_keys=right_distinct_keys,
        right_matched_keys=right_matched_keys,
        right_unmatched_keys=right_unmatched_keys,
        sample_unmatched_left_keys=sample_unmatched_left,
        sample_unmatched_right_keys=sample_unmatched_right,
        fan_out_detected=fan_out_detected,
        warnings=tuple(warnings),
    )


def create_linked_view(
    catalog: FabricCatalog,
    spec: EntityLinkSpec,
) -> OrganizedViewDescriptor:
    """Create and register a non-destructive entity-linked SQLite view with fan-out safety."""
    _validate_view_id(catalog, spec.view_id)
    if spec.view_id in (spec.left_id, spec.right_id):
        raise SchemaAlignmentError(f"view_id '{spec.view_id}' cannot match left_id or right_id.")

    diagnostics = preview_entity_link(catalog, spec)
    if diagnostics.cardinality == "M:N" and not spec.allow_many_to_many:
        raise LinkIntegrityError(
            f"Many-to-many entity link blocked for view '{spec.view_id}' "
            f"({spec.left_id} <-> {spec.right_id}: {diagnostics.left_rows} left rows "
            f"would expand to {diagnostics.result_rows} rows). "
            "Set allow_many_to_many=True to explicitly override.",
            diagnostics=diagnostics,
        )

    left_target = _resolve_target(catalog, spec.left_id)
    right_target = _resolve_target(catalog, spec.right_id)
    left_key_attrs = [_resolve_target_attribute(left_target, k) for k in spec.left_keys]
    right_key_attrs = [_resolve_target_attribute(right_target, k) for k in spec.right_keys]

    left_internal_cols = _relation_internal_columns(catalog, left_target.relation_name)
    select_exprs: list[str] = [f"l.{quote_ident(col)}" for col in left_internal_cols]
    used_names_lower: set[str] = {col.lower() for col in left_internal_cols}

    column_specs: list[dict[str, Any]] = []
    for attr in left_target.attributes:
        select_exprs.append(f"l.{quote_ident(attr.column_name)} AS {quote_ident(attr.column_name)}")
        used_names_lower.add(attr.column_name.lower())
        column_specs.append(
            {
                "column_name": attr.column_name,
                "original_name": attr.original_name,
                "sqlite_type": attr.sqlite_type,
                "logical_type": attr.logical_type,
                "unit_hint": attr.unit_hint,
                "description": attr.description,
                "coercion_warnings": attr.coercion_warnings,
            }
        )

    prefix = spec.right_prefix if spec.right_prefix else f"{spec.right_id}__"
    for attr in right_target.attributes:
        if attr.column_name.lower() not in used_names_lower:
            out_name = attr.column_name
        else:
            candidate = f"{prefix}{attr.column_name}"
            out_name = candidate
            suffix = 2
            while out_name.lower() in used_names_lower:
                out_name = f"{candidate}_{suffix}"
                suffix += 1
        used_names_lower.add(out_name.lower())
        select_exprs.append(f"r.{quote_ident(attr.column_name)} AS {quote_ident(out_name)}")
        column_specs.append(
            {
                "column_name": out_name,
                "original_name": attr.original_name,
                "sqlite_type": attr.sqlite_type,
                "logical_type": attr.logical_type,
                "unit_hint": attr.unit_hint,
                "description": attr.description,
                "coercion_warnings": attr.coercion_warnings,
            }
        )

    on_parts: list[str] = []
    for l_attr, r_attr in zip(left_key_attrs, right_key_attrs, strict=True):
        l_col = quote_ident(l_attr.column_name)
        r_col = quote_ident(r_attr.column_name)
        if spec.normalize_keys:
            on_parts.append(
                f"LOWER(TRIM(CAST(l.{l_col} AS TEXT))) = LOWER(TRIM(CAST(r.{r_col} AS TEXT)))"
            )
        elif (l_attr.sqlite_type == "TEXT") != (r_attr.sqlite_type == "TEXT"):
            on_parts.append(f"typeof(l.{l_col}) = typeof(r.{r_col}) AND l.{l_col} = r.{r_col}")
        else:
            on_parts.append(f"l.{l_col} = r.{r_col}")

    join_clause = "LEFT JOIN" if spec.join_type == "left" else "INNER JOIN"
    relation_name = f"view__{spec.view_id}"
    quoted_view = quote_ident(relation_name)
    create_sql = (
        f"CREATE VIEW {quoted_view} AS\n"
        f"SELECT {', '.join(select_exprs)}\n"
        f"FROM {quote_ident(left_target.relation_name)} AS l\n"
        f"{join_clause} {quote_ident(right_target.relation_name)} AS r\n"
        f"  ON {' AND '.join(on_parts)}"
    )

    with catalog.connection:
        catalog.connection.execute(f"DROP VIEW IF EXISTS {quoted_view}")
        catalog.connection.execute(create_sql)

    profiles = catalog.profile_relation_columns(relation_name, spec.view_id, column_specs)
    output_col_names = [p.column_name for p in profiles]
    attribute_coverage = _compute_per_dataset_coverage(
        catalog,
        relation_name,
        output_col_names,
        left_target.row_provenance_dataset_ids,
    )

    row_count_row = catalog.connection.execute(
        f"SELECT COUNT(*) AS cnt FROM {quoted_view}"  # noqa: S608
    ).fetchone()
    row_count = int(row_count_row["cnt"]) if row_count_row is not None else 0

    source_dataset_ids = tuple(
        dict.fromkeys([*left_target.source_dataset_ids, *right_target.source_dataset_ids])
    )
    identifiers, dimensions, measures, temporals, metadata_attributes = _partition_attributes(
        profiles
    )
    descriptor = OrganizedViewDescriptor(
        target_id=spec.view_id,
        title=spec.title,
        kind="entity_link",
        relation_name=relation_name,
        row_count=row_count,
        source_dataset_ids=source_dataset_ids,
        identifiers=identifiers,
        dimensions=dimensions,
        measures=measures,
        temporals=temporals,
        metadata_attributes=metadata_attributes,
        attribute_coverage=attribute_coverage,
        link_diagnostics=diagnostics,
        warnings=diagnostics.warnings,
    )
    catalog.register_view(spec.view_id, "entity_link", relation_name, descriptor, create_sql)
    return descriptor


def describe_for_dashboard(
    catalog: FabricCatalog,
    target_id: str,
) -> OrganizedViewDescriptor:
    """Return a uniform dashboard-readiness descriptor for any dataset or organized view."""
    try:
        return catalog.get_view_descriptor(target_id)
    except CatalogNotFoundError:
        pass

    ds = catalog.get_dataset(target_id)
    identifiers, dimensions, measures, temporals, metadata_attributes = _partition_attributes(
        ds.attributes
    )
    attribute_coverage = {
        attr.column_name: {
            ds.dataset_id: (attr.n_non_null / attr.n_total) if attr.n_total > 0 else 0.0
        }
        for attr in ds.attributes
    }
    warnings = tuple(dict.fromkeys(w for attr in ds.attributes for w in attr.coercion_warnings))
    return OrganizedViewDescriptor(
        target_id=ds.dataset_id,
        title=ds.name,
        kind="dataset",
        relation_name=ds.table_name,
        row_count=ds.row_count,
        source_dataset_ids=(ds.dataset_id,),
        identifiers=identifiers,
        dimensions=dimensions,
        measures=measures,
        temporals=temporals,
        metadata_attributes=metadata_attributes,
        attribute_coverage=attribute_coverage,
        link_diagnostics=None,
        warnings=warnings,
    )
