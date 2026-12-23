"""Cross-dataset attribute alignment, entity linking, and dashboard readiness for LabBoard."""

from __future__ import annotations

import difflib
import re
import sqlite3
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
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
    AttributeAlignmentItem,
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
_CANONICAL_LTRIM_CHARS = "abcdefghijklmnopqrstuvwxyz-_ :"
MAX_MN_MATERIALIZED_ROWS = 250_000

KeyMatchMode = Literal["exact", "normalized", "canonical"]

_GENERIC_ATTRIBUTE_TOKENS = frozenset(
    {
        "id",
        "uid",
        "code",
        "key",
        "value",
        "val",
        "score",
        "ratio",
        "count",
        "num",
        "number",
        "rate",
        "level",
        "index",
        "pct",
        "percent",
        "mean",
        "avg",
        "std",
        "min",
        "max",
        "total",
        "flag",
        "flags",
        "note",
        "notes",
        "date",
        "time",
        "type",
        "status",
        "group",
        "label",
        "name",
    }
)
_ENTITY_ID_SYNONYM_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"subject", "participant", "patient"}),
    frozenset({"sample", "specimen"}),
)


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


def _restore_view_after_error(
    catalog: FabricCatalog,
    quoted_view: str,
    previous_sql: str | None,
) -> None:
    """Drop an unfinished view and restore any prior SQL, retrying once on SQLite interrupt."""
    for attempt in range(2):
        try:
            with catalog.connection:
                catalog.connection.execute(f"DROP VIEW IF EXISTS {quoted_view}")
                if previous_sql is not None:
                    catalog.connection.execute(previous_sql)
            return
        except sqlite3.OperationalError as exc:
            if attempt == 0 and "interrupt" in str(exc).lower():
                continue
            raise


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


def _existing_dataset_ids(catalog: FabricCatalog) -> set[str]:
    return {
        str(row["dataset_id"])
        for row in catalog.connection.execute('SELECT "dataset_id" FROM "_lb_datasets"').fetchall()
    }


def _existing_view_ids(catalog: FabricCatalog) -> set[str]:
    return {
        str(row["view_id"])
        for row in catalog.connection.execute('SELECT "view_id" FROM "_lb_views"').fetchall()
    }


def _allocate_view_id(
    catalog: FabricCatalog,
    desired_view_id: str | None,
    default_base: str,
    *,
    replace_existing: bool = False,
) -> tuple[str, list[str]]:
    """Return a valid view_id, avoiding dataset/view collisions unless replace_existing=True."""
    existing_datasets = _existing_dataset_ids(catalog)
    existing_views = _existing_view_ids(catalog)
    decisions: list[str] = []

    if desired_view_id is not None:
        if not desired_view_id or not desired_view_id.strip() or "\x00" in desired_view_id:
            raise SchemaAlignmentError(f"Invalid view_id: {desired_view_id!r}")
        if desired_view_id.startswith(_INTERNAL_PREFIX):
            raise SchemaAlignmentError(
                f"view_id '{desired_view_id}' cannot use reserved prefix '{_INTERNAL_PREFIX}'."
            )
        if desired_view_id in existing_datasets:
            if replace_existing:
                raise SchemaAlignmentError(
                    f"view_id '{desired_view_id}' collides with an existing registered dataset_id."
                )
            occupied = existing_datasets | existing_views
            suffix = 2
            candidate = f"{desired_view_id}_{suffix}"
            while candidate in occupied:
                suffix += 1
                candidate = f"{desired_view_id}_{suffix}"
            decisions.append(
                f"Allocated view_id '{candidate}' because '{desired_view_id}' "
                "already exists as a dataset."
            )
            return candidate, decisions
        if desired_view_id in existing_views:
            if replace_existing:
                decisions.append(
                    f"Replacing existing view '{desired_view_id}' as explicitly requested."
                )
                return desired_view_id, decisions
            occupied = existing_datasets | existing_views
            suffix = 2
            candidate = f"{desired_view_id}_{suffix}"
            while candidate in occupied:
                suffix += 1
                candidate = f"{desired_view_id}_{suffix}"
            decisions.append(
                f"Allocated unique view_id '{candidate}' to avoid overwriting "
                f"existing view '{desired_view_id}'."
            )
            return candidate, decisions
        return desired_view_id, decisions

    base = _slugify_prefix(default_base)[:48].strip("_") or "organized_view"
    if base.startswith(_INTERNAL_PREFIX):
        base = f"v_{base}"
    occupied = existing_datasets | existing_views
    if base not in occupied:
        return base, decisions
    suffix = 2
    candidate = f"{base}_{suffix}"
    while candidate in occupied:
        suffix += 1
        candidate = f"{base}_{suffix}"
    decisions.append(f"Auto-allocated unique view_id '{candidate}' (avoiding existing '{base}').")
    return candidate, decisions


def _get_existing_view_sql(catalog: FabricCatalog, view_id: str) -> str | None:
    row = catalog.connection.execute(
        'SELECT "sql_definition" FROM "_lb_views" WHERE "view_id" = ?',
        (view_id,),
    ).fetchone()
    return str(row["sql_definition"]) if row is not None else None


def _view_depends_on_relation(
    catalog: FabricCatalog,
    start_target_id: str,
    forbidden_relation_name: str,
) -> bool:
    """Detect direct or transitive SQL view dependency cycles before replacing a view."""
    view_sqls = {
        str(row["view_id"]): (str(row["relation_name"]), str(row["sql_definition"]))
        for row in catalog.connection.execute(
            'SELECT "view_id", "relation_name", "sql_definition" FROM "_lb_views"'
        ).fetchall()
    }
    visited: set[str] = set()
    stack = [start_target_id]
    quoted_forbidden = quote_ident(forbidden_relation_name)

    while stack:
        current = stack.pop()
        if current in visited or current not in view_sqls:
            continue
        visited.add(current)
        _, sql_def = view_sqls[current]
        if quoted_forbidden in sql_def or forbidden_relation_name in sql_def:
            return True
        for other_vid, (other_rel, _) in view_sqls.items():
            if other_vid not in visited and (
                quote_ident(other_rel) in sql_def or other_rel in sql_def
            ):
                stack.append(other_vid)
    return False


def _cleanup_stale_dependent_views(
    catalog: FabricCatalog,
    updated_view_id: str,
) -> list[str]:
    """Remove any registered views whose SQL became invalid after updating updated_view_id."""
    removed: list[str] = []
    while True:
        rows = catalog.connection.execute(
            'SELECT "view_id", "relation_name" FROM "_lb_views" '
            'WHERE "view_id" != ? ORDER BY rowid ASC',
            (updated_view_id,),
        ).fetchall()
        newly_broken: list[tuple[str, str]] = []
        for row in rows:
            other_vid = str(row["view_id"])
            other_rel = str(row["relation_name"])
            try:
                catalog.connection.execute(
                    f"SELECT * FROM {quote_ident(other_rel)} LIMIT 0"  # noqa: S608
                ).fetchall()
            except sqlite3.OperationalError:
                newly_broken.append((other_vid, other_rel))
        if not newly_broken:
            break
        with catalog.connection:
            for other_vid, other_rel in newly_broken:
                catalog.connection.execute(f"DROP VIEW IF EXISTS {quote_ident(other_rel)}")
                catalog.connection.execute(
                    'DELETE FROM "_lb_views" WHERE "view_id" = ?',
                    (other_vid,),
                )
                removed.append(other_vid)
    return removed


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

    try:
        pragma_rows = catalog.connection.execute(
            f"PRAGMA table_info({quote_ident(descriptor.relation_name)})"
        ).fetchall()
    except sqlite3.OperationalError:
        pragma_rows = []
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
    populated = [a for a in attrs if a.n_non_null > 0]
    effective = populated if populated else list(attrs)
    types = {a.sqlite_type for a in effective}
    if types == {"INTEGER"}:
        return "INTEGER"
    if types.issubset({"INTEGER", "REAL"}):
        return "REAL"
    return "TEXT"


def _unify_logical_type(attrs: Sequence[AttributeProfile]) -> LogicalType | None:
    populated = [a for a in attrs if a.n_non_null > 0]
    effective = populated if populated else list(attrs)
    logicals = {a.logical_type for a in effective}
    if len(logicals) == 1:
        return next(iter(logicals))
    if logicals == {"integer", "float"}:
        return "float"
    return None


@dataclass
class _AlignmentCluster:
    """Mutable cluster of transitively matched attributes (<=1 column per dataset)."""

    members: dict[str, AttributeProfile] = field(default_factory=dict)
    edge_scores: list[float] = field(default_factory=list)
    allow_unit_mismatch: bool = False


def _same_entity_synonym_group(tok_a: str, tok_b: str) -> bool:
    return any(tok_a in grp and tok_b in grp for grp in _ENTITY_ID_SYNONYM_GROUPS)


def _tokens_semantically_related(
    tokens_left: list[str],
    tokens_right: list[str],
    *,
    both_identifiers: bool,
    name_sim: float,
) -> bool:
    """Guard against noisy substring/type-floor false positives in multi-dataset planning."""
    if not tokens_left or not tokens_right:
        return False
    if tokens_left == tokens_right:
        return True

    shared_exact = set(tokens_left) & set(tokens_right)
    non_generic_exact = shared_exact - _GENERIC_ATTRIBUTE_TOKENS
    if non_generic_exact:
        return True
    if shared_exact:
        if both_identifiers and bool(shared_exact & {"id", "uid", "code", "key"}):
            left_entity = set(tokens_left) - _GENERIC_ATTRIBUTE_TOKENS
            right_entity = set(tokens_right) - _GENERIC_ATTRIBUTE_TOKENS
            # Allow bare ID ('id' <-> 'subject_id') or synonym entity
            # ('subject_id' <-> 'participant_id'), but never merge distinct
            # entity types like 'sensor_id' <-> 'subject_id'.
            if not left_entity or not right_entity:
                return True
            if any(_same_entity_synonym_group(a, b) for a in left_entity for b in right_entity):
                return True
        if name_sim >= 0.65:
            return True

    if both_identifiers:
        for a in tokens_left:
            for b in tokens_right:
                if _same_entity_synonym_group(a, b):
                    return True

    for a in tokens_left:
        for b in tokens_right:
            if a in _GENERIC_ATTRIBUTE_TOKENS and b in _GENERIC_ATTRIBUTE_TOKENS:
                continue
            min_len = min(len(a), len(b))
            if min_len >= 3 and (a.startswith(b) or b.startswith(a)):
                return True
            if (
                min_len >= 5
                and a[:3] == b[:3]
                and difflib.SequenceMatcher(None, a, b).ratio() >= 0.72
            ):
                return True
    return False


def _cluster_concept_name(
    members: dict[str, AttributeProfile],
    dataset_order: Sequence[str],
) -> str:
    """Choose a deterministic, clean concept name for a multi-dataset attribute cluster."""
    candidates: list[str] = []
    for ds_id in dataset_order:
        if ds_id not in members:
            continue
        tokens = _tokenize_attribute_name(members[ds_id].original_name)
        name = "_".join(tokens) if tokens else _slugify_prefix(members[ds_id].column_name)
        if name:
            candidates.append(name)
    if not candidates:
        return "concept"
    counts = Counter(candidates)
    best = min(counts.keys(), key=lambda c: (-counts[c], len(c), c))
    if best.startswith(_INTERNAL_PREFIX):
        best = f"attr_{best}"
    return best


def _cluster_distinct_units(members: dict[str, AttributeProfile]) -> list[str]:
    return sorted(
        {
            attr.unit_hint.normalized_unit
            for attr in members.values()
            if attr.unit_hint.normalized_unit
        }
    )


def _clusters_type_compatible(
    left_members: dict[str, AttributeProfile],
    right_members: dict[str, AttributeProfile],
) -> bool:
    for l_attr in left_members.values():
        for r_attr in right_members.values():
            if _logical_type_compatibility(l_attr.logical_type, r_attr.logical_type) <= 0.0:
                return False
    return True


def plan_alignment(
    catalog: FabricCatalog,
    dataset_ids: Sequence[str] | None = None,
    *,
    view_id: str | None = None,
    title: str | None = None,
    allow_unit_mismatch: bool = False,
    include_unmapped_attributes: bool = True,
    min_score: float = 0.45,
    replace_existing: bool = False,
) -> dict[str, Any]:
    """Plan a multi-dataset transitive vertical alignment with unit-conflict separation.

    Returns a JSON-serializable dictionary containing a ready-to-run ``AlignmentSpec`` dict
    under ``"spec"``, clustered compatible concepts, explicit ``unit_conflicts``, unmapped
    columns, ``auto_decisions``, and ``can_materialize``.
    """
    if dataset_ids is None:
        resolved_ids = [ds.dataset_id for ds in catalog.list_datasets()]
    else:
        resolved_ids = list(dict.fromkeys(dataset_ids))

    if len(resolved_ids) < 2:
        raise SchemaAlignmentError(
            f"At least 2 datasets are required to plan an alignment (got {len(resolved_ids)})."
        )

    datasets: list[DatasetRecord] = [catalog.get_dataset(ds_id) for ds_id in resolved_ids]
    datasets_by_id = {ds.dataset_id: ds for ds in datasets}

    if len(datasets) == 2:
        default_base = (
            f"aligned_{_slugify_prefix(datasets[0].dataset_id)[:18]}_"
            f"{_slugify_prefix(datasets[1].dataset_id)[:18]}"
        )
    else:
        default_base = (
            f"aligned_{_slugify_prefix(datasets[0].dataset_id)[:14]}_{len(datasets)}_datasets"
        )

    resolved_view_id, auto_decisions = _allocate_view_id(
        catalog,
        view_id,
        default_base,
        replace_existing=replace_existing,
    )

    if title is not None and title.strip():
        resolved_title = title.strip()
    elif len(datasets) <= 3:
        resolved_title = "Aligned: " + " + ".join(ds.name for ds in datasets)
    else:
        resolved_title = (
            f"Aligned: {datasets[0].name} + {datasets[1].name} (+{len(datasets) - 2} more)"
        )

    # Build filtered pairwise edges across all 2..N datasets with strict semantic name guard.
    compatible_edges: list[tuple[float, str, str, str, str]] = []
    conflict_edges: list[tuple[float, str, str, str, str]] = []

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
                    both_ids = (
                        attr_left.role == "identifier" or attr_left.logical_type == "identifier"
                    ) and (
                        attr_right.role == "identifier" or attr_right.logical_type == "identifier"
                    )

                    if not _tokens_semantically_related(
                        tokens_left,
                        tokens_right,
                        both_identifiers=both_ids,
                        name_sim=name_sim,
                    ):
                        continue

                    # Boost synonym identifier pairs (e.g. subject_code <-> participant_id).
                    effective_name_sim = name_sim
                    if both_ids and effective_name_sim < 0.65:
                        if any(
                            _same_entity_synonym_group(a, b)
                            for a in tokens_left
                            for b in tokens_right
                        ):
                            effective_name_sim = max(effective_name_sim, 0.72)

                    if effective_name_sim < 0.45:
                        continue

                    unit_left = attr_left.unit_hint.normalized_unit
                    unit_right = attr_right.unit_hint.normalized_unit
                    unit_compatible = True
                    unit_adj = 0.0
                    if unit_left and unit_right:
                        if unit_left == unit_right:
                            unit_adj = 0.10
                        else:
                            unit_compatible = False
                            unit_adj = -0.10

                    if effective_name_sim == 1.0 and type_compat == 1.0 and unit_compatible:
                        score = 1.0
                    else:
                        score = max(
                            0.0,
                            min(1.0, 0.70 * effective_name_sim + 0.25 * type_compat + unit_adj),
                        )
                    score = round(score, 4)
                    if score < min_score:
                        continue

                    edge = (
                        score,
                        ds_left.dataset_id,
                        attr_left.column_name,
                        ds_right.dataset_id,
                        attr_right.column_name,
                    )
                    if unit_compatible:
                        compatible_edges.append(edge)
                    else:
                        conflict_edges.append(edge)

    compatible_edges.sort(key=lambda e: (-e[0], e[1], e[2], e[3], e[4]))
    conflict_edges.sort(key=lambda e: (-e[0], e[1], e[2], e[3], e[4]))

    # Initialize singleton clusters for every attribute across all selected datasets.
    node_to_cluster: dict[tuple[str, str], _AlignmentCluster] = {}
    for ds in datasets:
        for attr in ds.attributes:
            node_to_cluster[(ds.dataset_id, attr.column_name)] = _AlignmentCluster(
                members={ds.dataset_id: attr}
            )

    def _merge_clusters(
        c_left: _AlignmentCluster,
        c_right: _AlignmentCluster,
        score: float,
        *,
        mark_unit_mismatch: bool = False,
    ) -> _AlignmentCluster:
        c_left.members.update(c_right.members)
        c_left.edge_scores.extend(c_right.edge_scores)
        c_left.edge_scores.append(score)
        c_left.allow_unit_mismatch = (
            c_left.allow_unit_mismatch or c_right.allow_unit_mismatch or mark_unit_mismatch
        )
        for m_ds_id, m_attr in c_right.members.items():
            node_to_cluster[(m_ds_id, m_attr.column_name)] = c_left
        return c_left

    deferred_unit_conflicts: list[tuple[float, str, str, str, str]] = []

    # Pass 1: Greedy transitive clustering over unit-compatible edges (<=1 col per dataset).
    for score, l_ds, l_col, r_ds, r_col in compatible_edges:
        c_left = node_to_cluster[(l_ds, l_col)]
        c_right = node_to_cluster[(r_ds, r_col)]
        if c_left is c_right:
            c_left.edge_scores.append(score)
            continue
        if set(c_left.members) & set(c_right.members):
            continue
        if not _clusters_type_compatible(c_left.members, c_right.members):
            continue
        combined_units = sorted(
            {
                a.unit_hint.normalized_unit
                for a in (*c_left.members.values(), *c_right.members.values())
                if a.unit_hint.normalized_unit
            }
        )
        if len(combined_units) > 1:
            deferred_unit_conflicts.append((score, l_ds, l_col, r_ds, r_col))
            continue
        _merge_clusters(c_left, c_right, score)

    # Pass 2: Collect exact unit conflicts and optionally override when allow_unit_mismatch=True.
    all_conflict_edges = sorted(
        [*conflict_edges, *deferred_unit_conflicts],
        key=lambda e: (-e[0], e[1], e[2], e[3], e[4]),
    )
    # Track conflict groups on a separate cluster map so multi-dataset conflicts collapse cleanly.
    conflict_map: dict[tuple[str, str], _AlignmentCluster] = {}
    cloned_by_base_id: dict[int, _AlignmentCluster] = {}
    for node, base_cluster in node_to_cluster.items():
        base_id = id(base_cluster)
        if base_id not in cloned_by_base_id:
            cloned_by_base_id[base_id] = _AlignmentCluster(
                members=dict(base_cluster.members),
                edge_scores=list(base_cluster.edge_scores),
                allow_unit_mismatch=base_cluster.allow_unit_mismatch,
            )
        conflict_map[node] = cloned_by_base_id[base_id]

    conflict_clusters_by_id: dict[int, _AlignmentCluster] = {}
    for score, l_ds, l_col, r_ds, r_col in all_conflict_edges:
        cc_left = conflict_map[(l_ds, l_col)]
        cc_right = conflict_map[(r_ds, r_col)]
        if cc_left is cc_right:
            cc_left.edge_scores.append(score)
            continue
        if set(cc_left.members) & set(cc_right.members):
            continue
        if not _clusters_type_compatible(cc_left.members, cc_right.members):
            continue

        # Record combined conflict cluster for transparent reporting.
        cc_left.members.update(cc_right.members)
        cc_left.edge_scores.extend(cc_right.edge_scores)
        cc_left.edge_scores.append(score)
        for m_ds, m_attr in cc_right.members.items():
            conflict_map[(m_ds, m_attr.column_name)] = cc_left
        conflict_clusters_by_id.pop(id(cc_right), None)
        conflict_clusters_by_id[id(cc_left)] = cc_left

        # Only merge into the active alignment clusters if explicitly overridden.
        if allow_unit_mismatch:
            c_left = node_to_cluster[(l_ds, l_col)]
            c_right = node_to_cluster[(r_ds, r_col)]
            if c_left is not c_right and not (set(c_left.members) & set(c_right.members)):
                _merge_clusters(c_left, c_right, score, mark_unit_mismatch=True)

    # Extract multi-dataset active clusters deterministically.
    unique_active_clusters: list[_AlignmentCluster] = []
    seen_cluster_ids: set[int] = set()
    for ds in datasets:
        for attr in ds.attributes:
            cluster = node_to_cluster[(ds.dataset_id, attr.column_name)]
            cid = id(cluster)
            if cid not in seen_cluster_ids and len(cluster.members) >= 2:
                seen_cluster_ids.add(cid)
                unique_active_clusters.append(cluster)

    def _cluster_sort_key(c: _AlignmentCluster) -> tuple[int, float, str]:
        avg_score = sum(c.edge_scores) / len(c.edge_scores) if c.edge_scores else 0.0
        cname = _cluster_concept_name(c.members, resolved_ids)
        return (-len(c.members), -round(avg_score, 4), cname)

    unique_active_clusters.sort(key=_cluster_sort_key)

    used_concepts_lower: set[str] = set()
    aligned_items: list[AttributeAlignmentItem] = []
    aligned_concepts_meta: list[dict[str, Any]] = []
    mapped_cols_by_ds: dict[str, set[str]] = {ds_id: set() for ds_id in resolved_ids}

    for cluster in unique_active_clusters:
        base_name = _cluster_concept_name(cluster.members, resolved_ids)
        concept_name = base_name
        suffix = 2
        while concept_name.lower() in used_concepts_lower:
            concept_name = f"{base_name}_{suffix}"
            suffix += 1
        used_concepts_lower.add(concept_name.lower())

        sources = {
            ds_id: cluster.members[ds_id].column_name
            for ds_id in resolved_ids
            if ds_id in cluster.members
        }
        for ds_id, col_name in sources.items():
            mapped_cols_by_ds[ds_id].add(col_name)

        distinct_units = _cluster_distinct_units(cluster.members)
        needs_mismatch_flag = len(distinct_units) > 1 and cluster.allow_unit_mismatch
        avg_score = (
            round(sum(cluster.edge_scores) / len(cluster.edge_scores), 4)
            if cluster.edge_scores
            else 1.0
        )

        item = AttributeAlignmentItem(
            concept_name=concept_name,
            sources=sources,
            allow_unit_mismatch=needs_mismatch_flag,
        )
        aligned_items.append(item)
        aligned_concepts_meta.append(
            {
                "concept_name": concept_name,
                "sources": sources,
                "dataset_count": len(sources),
                "similarity_score": avg_score,
                "unit": distinct_units[0] if len(distinct_units) == 1 else None,
                "allow_unit_mismatch": needs_mismatch_flag,
                "units_by_dataset": {
                    ds_id: cluster.members[ds_id].unit_hint.normalized_unit for ds_id in sources
                },
            }
        )

    # Build deterministic unit_conflicts report.
    unit_conflicts: list[dict[str, Any]] = []
    for c_cluster in sorted(conflict_clusters_by_id.values(), key=_cluster_sort_key):
        distinct_units = _cluster_distinct_units(c_cluster.members)
        if len(distinct_units) <= 1:
            continue
        concept_name = _cluster_concept_name(c_cluster.members, resolved_ids)
        sources = {
            ds_id: c_cluster.members[ds_id].column_name
            for ds_id in resolved_ids
            if ds_id in c_cluster.members
        }
        units = {
            ds_id: c_cluster.members[ds_id].unit_hint.normalized_unit
            for ds_id in sources
            if c_cluster.members[ds_id].unit_hint.normalized_unit
        }
        raw_units = {
            ds_id: c_cluster.members[ds_id].unit_hint.raw_unit
            for ds_id in sources
            if c_cluster.members[ds_id].unit_hint.raw_unit
        }
        avg_score = (
            round(sum(c_cluster.edge_scores) / len(c_cluster.edge_scores), 4)
            if c_cluster.edge_scores
            else 0.0
        )
        details = ", ".join(f"{ds_id}.{sources[ds_id]}='{units[ds_id]}'" for ds_id in units)
        reason = f"Incompatible units for '{concept_name}' ({details}). " + (
            "Explicitly overridden with allow_unit_mismatch=True "
            "(raw values preserved without conversion)."
            if allow_unit_mismatch
            else "Kept separate to avoid silent unit conversion; "
            "set allow_unit_mismatch=True to override."
        )
        unit_conflicts.append(
            {
                "concept_name": concept_name,
                "sources": sources,
                "units": units,
                "raw_units": raw_units,
                "distinct_units": distinct_units,
                "similarity_score": avg_score,
                "overridden": bool(allow_unit_mismatch),
                "reason": reason,
            }
        )

    unmapped_attributes: dict[str, list[str]] = {
        ds_id: [
            attr.column_name
            for attr in datasets_by_id[ds_id].attributes
            if attr.column_name not in mapped_cols_by_ds[ds_id]
        ]
        for ds_id in resolved_ids
    }
    has_unmapped = any(unmapped_attributes.values())

    spec = AlignmentSpec(
        view_id=resolved_view_id,
        title=resolved_title,
        dataset_ids=tuple(resolved_ids),
        aligned_attributes=tuple(aligned_items),
        include_unmapped_attributes=include_unmapped_attributes,
    )

    can_materialize = bool(aligned_items) or (include_unmapped_attributes and has_unmapped)
    auto_decisions.append(
        f"Clustered {len(aligned_items)} unit-compatible concept(s) across "
        f"{len(resolved_ids)} datasets."
    )
    if unit_conflicts:
        if allow_unit_mismatch:
            auto_decisions.append(
                f"Included {len(unit_conflicts)} unit-conflicting concept(s) with "
                "allow_unit_mismatch=True (no silent conversion)."
            )
        else:
            auto_decisions.append(
                f"Excluded {len(unit_conflicts)} unit-conflicting concept(s) from automatic "
                "alignment; conflicting columns remain preserved as machine-exclusive columns."
            )
    if not can_materialize:
        auto_decisions.append(
            "No aligned or unmapped attributes remain; enable "
            "include_unmapped_attributes=True or lower min_score."
        )

    conflict_columns = {
        (ds_id, col_name)
        for conflict in unit_conflicts
        for ds_id, col_name in conflict["sources"].items()
    }
    schema_matrix = _build_schema_matrix(
        datasets,
        aligned_concepts_meta,
        unmapped_attributes,
        conflict_columns,
    )

    return {
        "view_id": resolved_view_id,
        "title": resolved_title,
        "dataset_ids": resolved_ids,
        "spec": spec.model_dump(mode="json"),
        "aligned_concepts": aligned_concepts_meta,
        "unit_conflicts": unit_conflicts,
        "unmapped_attributes": unmapped_attributes,
        "auto_decisions": auto_decisions,
        "can_materialize": can_materialize,
        "schema_matrix": schema_matrix,
    }


def _schema_matrix_cell(attr: AttributeProfile | None) -> dict[str, Any]:
    if attr is None:
        return {
            "source_column": None,
            "present": False,
            "coverage_ratio": 0.0,
            "sqlite_type": None,
            "unit": None,
            "n_censored": 0,
        }
    coverage = attr.n_non_null / attr.n_total if attr.n_total > 0 else 0.0
    return {
        "source_column": attr.column_name,
        "present": True,
        "coverage_ratio": round(max(0.0, min(1.0, coverage)), 4),
        "sqlite_type": attr.sqlite_type,
        "unit": attr.unit_hint.normalized_unit,
        "n_censored": attr.n_censored,
    }


def _build_schema_matrix(
    datasets: Sequence[DatasetRecord],
    aligned_concepts_meta: Sequence[dict[str, Any]],
    unmapped_attributes: dict[str, list[str]],
    conflict_columns: set[tuple[str, str]],
) -> dict[str, Any]:
    """Build a per-concept x per-dataset presence/coverage/type/unit grid (no conversion)."""
    attrs_by_ds: dict[str, dict[str, AttributeProfile]] = {
        ds.dataset_id: {a.column_name: a for a in ds.attributes} for ds in datasets
    }
    rows: list[dict[str, Any]] = []

    for concept in aligned_concepts_meta:
        sources: dict[str, str] = concept["sources"]
        members = {ds_id: attrs_by_ds[ds_id][col] for ds_id, col in sources.items()}
        populated = [a for a in members.values() if a.n_non_null > 0]
        resolved_type = _unify_sqlite_type(list(members.values()))
        distinct_units = _cluster_distinct_units(members)
        cells = {ds.dataset_id: _schema_matrix_cell(members.get(ds.dataset_id)) for ds in datasets}
        rows.append(
            {
                "concept_name": concept["concept_name"],
                "is_aligned": True,
                "is_exclusive": False,
                "unit_conflict": len(distinct_units) > 1,
                "type_promoted": any(a.sqlite_type != resolved_type for a in populated),
                "has_censored": any(a.n_censored > 0 for a in members.values()),
                "resolved_type": resolved_type,
                "resolved_unit": distinct_units[0] if len(distinct_units) == 1 else None,
                "cells": cells,
            }
        )

    exclusive: list[tuple[str, str, AttributeProfile]] = [
        (ds.dataset_id, col, attrs_by_ds[ds.dataset_id][col])
        for ds in datasets
        for col in unmapped_attributes.get(ds.dataset_id, [])
    ]
    name_counts = Counter(col for _, col, _ in exclusive)
    for ds_id, col, attr in exclusive:
        concept_name = col if name_counts[col] == 1 else f"{ds_id}.{col}"
        cells = {
            ds.dataset_id: _schema_matrix_cell(attr if ds.dataset_id == ds_id else None)
            for ds in datasets
        }
        rows.append(
            {
                "concept_name": concept_name,
                "is_aligned": False,
                "is_exclusive": True,
                "unit_conflict": (ds_id, col) in conflict_columns,
                "type_promoted": False,
                "has_censored": attr.n_censored > 0,
                "resolved_type": attr.sqlite_type,
                "resolved_unit": attr.unit_hint.normalized_unit,
                "cells": cells,
            }
        )

    return {
        "datasets": [
            {"dataset_id": ds.dataset_id, "name": ds.name, "row_count": ds.row_count}
            for ds in datasets
        ],
        "rows": rows,
    }


def auto_align_datasets(
    catalog: FabricCatalog,
    dataset_ids: Sequence[str] | None = None,
    *,
    view_id: str | None = None,
    title: str | None = None,
    allow_unit_mismatch: bool = False,
    include_unmapped_attributes: bool = True,
    min_score: float = 0.45,
    replace_existing: bool = False,
) -> OrganizedViewDescriptor:
    """Plan and immediately materialize a multi-dataset aligned view."""
    plan = plan_alignment(
        catalog,
        dataset_ids,
        view_id=view_id,
        title=title,
        allow_unit_mismatch=allow_unit_mismatch,
        include_unmapped_attributes=include_unmapped_attributes,
        min_score=min_score,
        replace_existing=replace_existing,
    )
    spec = AlignmentSpec.model_validate(plan["spec"])
    return create_aligned_view(catalog, spec)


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
    previous_sql = _get_existing_view_sql(catalog, spec.view_id)

    try:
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
    except Exception:
        _restore_view_after_error(catalog, quoted_view, previous_sql)
        raise

    removed_stale = _cleanup_stale_dependent_views(catalog, spec.view_id)
    for dep_id in removed_stale:
        view_warnings.append(
            f"Removed stale dependent view '{dep_id}' whose SQL became invalid "
            f"after updating '{spec.view_id}'."
        )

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


def _canonical_id_core(raw_value: str) -> str:
    """Extract canonical ID core (matching pure SQLite _canonical_key_sql 1-to-1).

    Strips leading whitespace, lowercases, and when the value consists of an optional
    alphabetic/separator prefix followed purely by digits (e.g. 'SUB-0042', '0042', '42'),
    normalizes to the leading-zero-stripped numeric core ('42', or '0' for all zeros).
    Non-matching values (e.g. ISO dates '2025-01-10', 'A1-B2', plain labels) remain
    simply trimmed and lowercased.
    """
    norm = raw_value.strip().lower()
    stripped = norm.lstrip(_CANONICAL_LTRIM_CHARS)
    if stripped and stripped.isascii() and stripped.isdigit():
        core = stripped.lstrip("0")
        return core if core else "0"
    return norm


def _canonical_prefix_of(raw_value: str) -> tuple[str | None, str]:
    """Return (alphabetic_prefix_or_none, canonical_core) for collision safety checks."""
    norm = raw_value.strip().lower()
    stripped = norm.lstrip(_CANONICAL_LTRIM_CHARS)
    if stripped and stripped.isascii() and stripped.isdigit():
        prefix_part = norm[: len(norm) - len(stripped)]
        alpha_prefix = re.sub(r"[^a-z]+", "", prefix_part)
        core = stripped.lstrip("0") or "0"
        return (alpha_prefix or None), core
    return None, norm


def _canonical_key_sql(col_sql: str) -> str:
    """Return a pure standard-SQLite expression matching _canonical_id_core (no Python UDFs)."""
    norm = f"LOWER(TRIM(CAST({col_sql} AS TEXT)))"
    ltrim_lit = _quote_sql_string(_CANONICAL_LTRIM_CHARS)
    sp = f"LTRIM({norm}, {ltrim_lit})"
    return (
        f"CASE WHEN {sp} != '' AND {sp} NOT GLOB '*[^0-9]*' "
        f"THEN CASE WHEN LTRIM({sp}, '0') = '' THEN '0' ELSE LTRIM({sp}, '0') END "
        f"ELSE {norm} END"
    )


def _key_expr_sql(col_sql: str, mode: KeyMatchMode) -> str:
    if mode == "canonical":
        return _canonical_key_sql(col_sql)
    if mode == "normalized":
        return f"LOWER(TRIM(CAST({col_sql} AS TEXT)))"
    return col_sql


def _fetch_composite_key_counts(
    catalog: FabricCatalog,
    relation_name: str,
    key_columns: Sequence[str],
    *,
    normalize_keys: bool = False,
    column_modes: Sequence[KeyMatchMode] | None = None,
) -> tuple[int, dict[tuple[Any, ...], int], int]:
    quoted_rel = quote_ident(relation_name)
    total_row = catalog.connection.execute(
        f"SELECT COUNT(*) AS cnt FROM {quoted_rel}"  # noqa: S608
    ).fetchone()
    total_rows = int(total_row["cnt"]) if total_row is not None else 0

    if column_modes is not None:
        modes = tuple(column_modes)
    else:
        default_mode: KeyMatchMode = "normalized" if normalize_keys else "exact"
        modes = (default_mode,) * len(key_columns)

    key_exprs = [
        _key_expr_sql(quote_ident(col), mode) for col, mode in zip(key_columns, modes, strict=True)
    ]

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


def _diagnostics_from_key_counts(
    *,
    left_id: str,
    right_id: str,
    join_type: Literal["left", "inner"],
    left_rows: int,
    left_counts: dict[tuple[Any, ...], int],
    left_null_rows: int,
    right_rows: int,
    right_counts: dict[tuple[Any, ...], int],
    right_null_rows: int,
    extra_warnings: Sequence[str] = (),
    exact_matched_rows: int | None = None,
    normalized_matched_rows: int | None = None,
    applied_canonical: bool = False,
) -> LinkDiagnostics:
    matched_keys = set(left_counts) & set(right_counts)
    unmatched_left_keys = set(left_counts) - matched_keys
    unmatched_right_keys = set(right_counts) - matched_keys

    left_matched_rows = sum(left_counts[k] for k in matched_keys)
    left_unmatched_rows = left_rows - left_matched_rows
    left_coverage_ratio = (left_matched_rows / left_rows) if left_rows > 0 else 0.0

    matched_result_rows = sum(left_counts[k] * right_counts[k] for k in matched_keys)
    if join_type == "left":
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

    warnings: list[str] = list(extra_warnings)
    if cardinality == "empty":
        warnings.append(f"No matching keys found between '{left_id}' and '{right_id}'.")
    if cardinality == "M:N":
        warnings.append(
            f"Many-to-many (M:N) join detected between '{left_id}' and '{right_id}': "
            f"{left_rows} left row(s) expand to {result_rows} result row(s)."
        )
    elif fan_out_detected:
        warnings.append(
            f"Row fan-out detected ({cardinality}): {left_rows} left row(s) expand to "
            f"{result_rows} result row(s) when linking '{left_id}' to '{right_id}'."
        )
    if left_unmatched_rows > 0:
        warnings.append(
            f"{left_unmatched_rows} of {left_rows} left row(s) in '{left_id}' "
            f"had no match in '{right_id}'."
        )
    if right_unmatched_keys > 0:
        warnings.append(
            f"{right_unmatched_keys} of {right_distinct_keys} distinct key(s) in "
            f"'{right_id}' were unmatched."
        )
    if left_null_rows > 0:
        warnings.append(f"{left_null_rows} row(s) in '{left_id}' have NULL join key(s).")
    if right_null_rows > 0:
        warnings.append(f"{right_null_rows} row(s) in '{right_id}' have NULL join key(s).")

    # Key-match tiers: exact rows, rows rescued by trim/case, rows rescued by canonical core.
    exact_rows = left_matched_rows if exact_matched_rows is None else exact_matched_rows
    exact_rows = max(0, min(exact_rows, left_matched_rows))
    if applied_canonical and normalized_matched_rows is not None:
        norm_rows = max(exact_rows, min(normalized_matched_rows, left_matched_rows))
    else:
        norm_rows = left_matched_rows
    key_match_breakdown = {
        "exact": exact_rows,
        "normalized": norm_rows - exact_rows,
        "canonical": left_matched_rows - norm_rows,
    }

    # Per-left-row right-match multiplicity (NULL-key and unmatched left rows match 0).
    buckets = {"0": left_unmatched_rows, "1": 0, "2": 0, "3_5": 0, "6_plus": 0}
    for key in matched_keys:
        multiplicity = right_counts[key]
        if multiplicity == 1:
            bucket = "1"
        elif multiplicity == 2:
            bucket = "2"
        elif multiplicity <= 5:
            bucket = "3_5"
        else:
            bucket = "6_plus"
        buckets[bucket] += left_counts[key]

    return LinkDiagnostics(
        left_id=left_id,
        right_id=right_id,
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
        left_null_key_rows=left_null_rows,
        left_non_null_unmatched_rows=left_unmatched_rows - left_null_rows,
        right_null_key_rows=right_null_rows,
        row_multiplier=round(result_rows / left_rows, 4) if left_rows > 0 else 1.0,
        key_match_breakdown=key_match_breakdown,
        multiplicity_buckets=buckets,
    )


def _matched_left_rows(
    left_counts: dict[tuple[Any, ...], int],
    right_counts: dict[tuple[Any, ...], int],
) -> int:
    return sum(cnt for key, cnt in left_counts.items() if key in right_counts)


def _composite_tier_matched_rows(
    catalog: FabricCatalog,
    left_relation: str,
    left_columns: Sequence[str],
    right_relation: str,
    right_columns: Sequence[str],
    modes: Sequence[KeyMatchMode],
) -> tuple[int | None, int | None]:
    """Return matched left rows under all-exact and all-normalized keys (None if not needed)."""
    needs_exact = any(m != "exact" for m in modes)
    needs_norm = "canonical" in modes
    results: list[int | None] = []
    for needed, tier in ((needs_exact, "exact"), (needs_norm, "normalized")):
        if not needed:
            results.append(None)
            continue
        tier_modes: tuple[KeyMatchMode, ...] = (
            ("exact",) * len(left_columns)
            if tier == "exact"
            else ("normalized",) * len(left_columns)
        )
        _, l_cnt, _ = _fetch_composite_key_counts(
            catalog, left_relation, left_columns, column_modes=tier_modes
        )
        _, r_cnt, _ = _fetch_composite_key_counts(
            catalog, right_relation, right_columns, column_modes=tier_modes
        )
        results.append(_matched_left_rows(l_cnt, r_cnt))
    return results[0], results[1]


def _preview_entity_link_with_modes(
    catalog: FabricCatalog,
    spec: EntityLinkSpec,
    *,
    column_modes: Sequence[KeyMatchMode] | None = None,
) -> LinkDiagnostics:
    """Compute exact link diagnostics for exact, normalized, or canonical key matching."""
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

    if column_modes is not None:
        if len(column_modes) != len(spec.left_keys):
            raise SchemaAlignmentError("column_modes length must match left_keys length.")
        resolved_modes = tuple(column_modes)
    else:
        default_mode: KeyMatchMode = "normalized" if spec.normalize_keys else "exact"
        resolved_modes = (default_mode,) * len(spec.left_keys)

    left_rows, left_counts, left_null_rows = _fetch_composite_key_counts(
        catalog,
        left_target.relation_name,
        [a.column_name for a in left_key_attrs],
        column_modes=resolved_modes,
    )
    right_rows, right_counts, right_null_rows = _fetch_composite_key_counts(
        catalog,
        right_target.relation_name,
        [a.column_name for a in right_key_attrs],
        column_modes=resolved_modes,
    )

    extra_warnings: list[str] = []
    if "canonical" in resolved_modes:
        extra_warnings.append(
            "Canonical ID core matching applied on join keys (prefixes/leading zeros normalized "
            "for matching only; raw key values preserved untouched)."
        )

    exact_matched, norm_matched = _composite_tier_matched_rows(
        catalog,
        left_target.relation_name,
        [a.column_name for a in left_key_attrs],
        right_target.relation_name,
        [a.column_name for a in right_key_attrs],
        resolved_modes,
    )
    return _diagnostics_from_key_counts(
        left_id=spec.left_id,
        right_id=spec.right_id,
        join_type=spec.join_type,
        left_rows=left_rows,
        left_counts=left_counts,
        left_null_rows=left_null_rows,
        right_rows=right_rows,
        right_counts=right_counts,
        right_null_rows=right_null_rows,
        extra_warnings=extra_warnings,
        exact_matched_rows=exact_matched,
        normalized_matched_rows=norm_matched,
        applied_canonical="canonical" in resolved_modes,
    )


def preview_entity_link(
    catalog: FabricCatalog,
    spec: EntityLinkSpec,
) -> LinkDiagnostics:
    """Compute exact cardinality, coverage, unmatched keys, and fan-out diagnostics."""
    return _preview_entity_link_with_modes(catalog, spec)


def _create_linked_view_with_modes(
    catalog: FabricCatalog,
    spec: EntityLinkSpec,
    *,
    column_modes: Sequence[KeyMatchMode] | None = None,
    max_mn_result_rows: int | None = MAX_MN_MATERIALIZED_ROWS,
) -> OrganizedViewDescriptor:
    """Create and register an entity-linked SQLite view with explicit per-key match modes."""
    _validate_view_id(catalog, spec.view_id)
    if spec.view_id in (spec.left_id, spec.right_id):
        raise SchemaAlignmentError(f"view_id '{spec.view_id}' cannot match left_id or right_id.")

    relation_name = f"view__{spec.view_id}"
    if _view_depends_on_relation(catalog, spec.left_id, relation_name) or _view_depends_on_relation(
        catalog, spec.right_id, relation_name
    ):
        raise SchemaAlignmentError(
            f"view_id '{spec.view_id}' would create a circular view dependency."
        )

    if column_modes is not None:
        resolved_modes = tuple(column_modes)
    else:
        default_mode: KeyMatchMode = "normalized" if spec.normalize_keys else "exact"
        resolved_modes = (default_mode,) * len(spec.left_keys)

    diagnostics = _preview_entity_link_with_modes(catalog, spec, column_modes=resolved_modes)
    if diagnostics.cardinality == "M:N" and not spec.allow_many_to_many:
        raise LinkIntegrityError(
            f"Many-to-many entity link blocked for view '{spec.view_id}' "
            f"({spec.left_id} <-> {spec.right_id}: {diagnostics.left_rows} left rows "
            f"would expand to {diagnostics.result_rows} rows). "
            "Set allow_many_to_many=True to explicitly override.",
            diagnostics=diagnostics,
        )
    if (
        diagnostics.cardinality == "M:N"
        and max_mn_result_rows is not None
        and diagnostics.result_rows > max_mn_result_rows
    ):
        raise LinkIntegrityError(
            f"Many-to-many entity link '{spec.view_id}' ({spec.left_id} <-> {spec.right_id}) "
            f"would expand {diagnostics.left_rows} left rows to "
            f"{diagnostics.result_rows:,} rows ({diagnostics.row_multiplier:.2f}x fan-out), "
            f"exceeding the {max_mn_result_rows:,}-row M:N safety cap. "
            "Choose a more specific entity or composite join key.",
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
    for l_attr, r_attr, mode in zip(left_key_attrs, right_key_attrs, resolved_modes, strict=True):
        l_col = f"l.{quote_ident(l_attr.column_name)}"
        r_col = f"r.{quote_ident(r_attr.column_name)}"
        if mode == "canonical":
            on_parts.append(f"{_canonical_key_sql(l_col)} = {_canonical_key_sql(r_col)}")
        elif mode == "normalized":
            on_parts.append(
                f"LOWER(TRIM(CAST({l_col} AS TEXT))) = LOWER(TRIM(CAST({r_col} AS TEXT)))"
            )
        elif (l_attr.sqlite_type == "TEXT") != (r_attr.sqlite_type == "TEXT"):
            on_parts.append(f"typeof({l_col}) = typeof({r_col}) AND {l_col} = {r_col}")
        else:
            on_parts.append(f"{l_col} = {r_col}")

    join_clause = "LEFT JOIN" if spec.join_type == "left" else "INNER JOIN"
    quoted_view = quote_ident(relation_name)
    create_sql = (
        f"CREATE VIEW {quoted_view} AS\n"
        f"SELECT {', '.join(select_exprs)}\n"
        f"FROM {quote_ident(left_target.relation_name)} AS l\n"
        f"{join_clause} {quote_ident(right_target.relation_name)} AS r\n"
        f"  ON {' AND '.join(on_parts)}"
    )

    previous_sql = _get_existing_view_sql(catalog, spec.view_id)
    try:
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
    except Exception:
        _restore_view_after_error(catalog, quoted_view, previous_sql)
        raise

    removed_stale = _cleanup_stale_dependent_views(catalog, spec.view_id)
    view_warnings = list(diagnostics.warnings)
    for dep_id in removed_stale:
        view_warnings.append(
            f"Removed stale dependent view '{dep_id}' whose SQL became invalid "
            f"after updating '{spec.view_id}'."
        )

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
        warnings=tuple(view_warnings),
    )
    catalog.register_view(spec.view_id, "entity_link", relation_name, descriptor, create_sql)
    return descriptor


def create_linked_view(
    catalog: FabricCatalog,
    spec: EntityLinkSpec,
    *,
    max_mn_result_rows: int | None = MAX_MN_MATERIALIZED_ROWS,
) -> OrganizedViewDescriptor:
    """Create and register a non-destructive entity-linked SQLite view with fan-out safety."""
    return _create_linked_view_with_modes(
        catalog,
        spec,
        max_mn_result_rows=max_mn_result_rows,
    )


@dataclass(frozen=True)
class _ColumnKeyProfile:
    """Cached single-column key distributions across exact, normalized, and canonical modes."""

    attr: AttributeProfile
    total_rows: int
    null_rows: int
    exact_counts: dict[Any, int]
    norm_counts: dict[str, int]
    canon_counts: dict[str, int]
    canon_safe: bool


@dataclass(frozen=True)
class _EvaluatedLinkCandidate:
    """Scored candidate key pairing (single or composite) for plan_entity_link."""

    left_keys: tuple[str, ...]
    right_keys: tuple[str, ...]
    column_modes: tuple[KeyMatchMode, ...]
    diagnostics: LinkDiagnostics
    score: float
    single_key_upgrade_from: tuple[str, str, CardinalityKind] | None = None


def _is_primary_link_candidate(attr: AttributeProfile) -> bool:
    if attr.n_non_null == 0:
        return False
    if attr.sqlite_type == "REAL":
        return False
    if attr.logical_type in ("float", "boolean", "json_nested"):
        return False
    if attr.is_candidate_key or attr.role == "identifier" or attr.logical_type == "identifier":
        return True
    return attr.logical_type in ("integer", "categorical", "text", "temporal") and (
        attr.n_distinct >= 2
    )


def _is_secondary_link_candidate(attr: AttributeProfile) -> bool:
    if attr.n_non_null == 0:
        return False
    if attr.sqlite_type == "REAL":
        return False
    return attr.logical_type not in ("float", "json_nested")


def _select_candidate_columns(
    attrs: Sequence[AttributeProfile],
    *,
    predicate: Any,
    limit: int,
) -> list[AttributeProfile]:
    eligible = [a for a in attrs if predicate(a)]
    eligible.sort(
        key=lambda a: (
            0 if a.is_candidate_key else 1,
            0 if (a.role == "identifier" or a.logical_type == "identifier") else 1,
            0 if a.role in ("dimension", "temporal") else 1,
            -a.uniqueness_ratio,
            a.column_name,
        )
    )
    return eligible[:limit]


def _fetch_column_key_profile(
    catalog: FabricCatalog,
    relation_name: str,
    attr: AttributeProfile,
    total_rows: int,
) -> _ColumnKeyProfile:
    quoted_rel = quote_ident(relation_name)
    quoted_col = quote_ident(attr.column_name)
    query = (
        f"SELECT {quoted_col} AS raw_val, COUNT(*) AS cnt "  # noqa: S608
        f"FROM {quoted_rel} WHERE {quoted_col} IS NOT NULL GROUP BY {quoted_col}"
    )

    exact_counts: dict[Any, int] = {}
    norm_counts: dict[str, int] = {}
    canon_counts: dict[str, int] = {}
    prefixes_by_core: dict[str, set[str]] = {}
    non_null_rows = 0

    for row in catalog.connection.execute(query).fetchall():
        raw_val = row["raw_val"]
        cnt = int(row["cnt"])
        non_null_rows += cnt
        exact_counts[raw_val] = exact_counts.get(raw_val, 0) + cnt

        raw_str = str(raw_val)
        norm_key = raw_str.strip().lower()
        norm_counts[norm_key] = norm_counts.get(norm_key, 0) + cnt

        alpha_prefix, canon_key = _canonical_prefix_of(raw_str)
        canon_counts[canon_key] = canon_counts.get(canon_key, 0) + cnt
        if alpha_prefix is not None:
            prefixes_by_core.setdefault(canon_key, set()).add(alpha_prefix)

    # Canonicalization is unsafe if two distinct alphabetic prefixes collide on the same core
    # (e.g. 'A-01' and 'B-01' both mapping to '1').
    canon_safe = all(len(prefixes) <= 1 for prefixes in prefixes_by_core.values())
    return _ColumnKeyProfile(
        attr=attr,
        total_rows=total_rows,
        null_rows=total_rows - non_null_rows,
        exact_counts=exact_counts,
        norm_counts=norm_counts,
        canon_counts=canon_counts,
        canon_safe=canon_safe,
    )


def _canonical_pair_semantically_eligible(
    l_attr: AttributeProfile,
    r_attr: AttributeProfile,
    name_sim: float,
) -> bool:
    """Block accidental canonical links between IDs and unrelated numeric measures (e.g. age=42)."""
    l_is_id = (
        l_attr.is_candidate_key
        or l_attr.role == "identifier"
        or l_attr.logical_type == "identifier"
    )
    r_is_id = (
        r_attr.is_candidate_key
        or r_attr.role == "identifier"
        or r_attr.logical_type == "identifier"
    )
    l_has_unit_measure = l_attr.role == "measure" and bool(l_attr.unit_hint.normalized_unit)
    r_has_unit_measure = r_attr.role == "measure" and bool(r_attr.unit_hint.normalized_unit)

    if (l_has_unit_measure or r_has_unit_measure) and name_sim < 0.65:
        return False
    if l_is_id and r_is_id:
        return True
    if (l_is_id or r_is_id) and (
        name_sim >= 0.40
        or (l_attr.role != "measure" and r_attr.role != "measure")
        or (
            (
                l_is_id
                and r_attr.logical_type == "integer"
                and not r_has_unit_measure
                and name_sim >= 0.25
            )
            or (
                r_is_id
                and l_attr.logical_type == "integer"
                and not l_has_unit_measure
                and name_sim >= 0.25
            )
        )
    ):
        return True
    return name_sim >= 0.60


def _cardinality_tier(cardinality: CardinalityKind) -> float:
    if cardinality == "1:1":
        return 4.0
    if cardinality == "N:1":
        return 3.7
    if cardinality == "1:N":
        return 2.0
    if cardinality == "M:N":
        return 1.0
    return 0.0


def _score_link_candidate(
    left_attrs: Sequence[AttributeProfile],
    right_attrs: Sequence[AttributeProfile],
    column_modes: Sequence[KeyMatchMode],
    diagnostics: LinkDiagnostics,
) -> float:
    if diagnostics.cardinality == "empty" or diagnostics.left_matched_rows == 0:
        return -1.0

    tier = _cardinality_tier(diagnostics.cardinality)
    right_cov = (
        diagnostics.right_matched_keys / diagnostics.right_distinct_keys
        if diagnostics.right_distinct_keys > 0
        else 0.0
    )
    cov_score = 0.60 * diagnostics.left_coverage_ratio + 0.40 * right_cov

    # Primary column role & name quality.
    l0, r0 = left_attrs[0], right_attrs[0]
    l0_id = l0.is_candidate_key or l0.role == "identifier" or l0.logical_type == "identifier"
    r0_id = r0.is_candidate_key or r0.role == "identifier" or r0.logical_type == "identifier"
    if l0_id and r0_id:
        role_bonus = 0.35
    elif l0_id or r0_id:
        role_bonus = 0.15
    elif l0.role == "measure" and r0.role == "measure":
        role_bonus = -0.40
    else:
        role_bonus = 0.0

    name_sims = [
        _name_similarity(
            _tokenize_attribute_name(la.original_name),
            _tokenize_attribute_name(ra.original_name),
        )
        for la, ra in zip(left_attrs, right_attrs, strict=True)
    ]
    avg_name_sim = sum(name_sims) / len(name_sims)

    # Prefer simpler match modes on ties (exact > normalized > canonical) and fewer keys on ties.
    mode_penalty = sum(
        0.0 if m == "exact" else (0.015 if m == "normalized" else 0.035) for m in column_modes
    )
    composite_tie = -0.02 if len(left_attrs) > 1 else 0.0
    return round(
        tier + cov_score + role_bonus + 0.20 * avg_name_sim - mode_penalty + composite_tie,
        6,
    )


def _should_upgrade_mode(
    current_diag: LinkDiagnostics,
    candidate_diag: LinkDiagnostics,
    *,
    allow_many_to_many: bool,
) -> bool:
    """Return True if candidate match mode strictly increases matches without unsafe fan-out."""
    if candidate_diag.left_matched_rows <= current_diag.left_matched_rows:
        return False
    if current_diag.cardinality == "empty":
        if candidate_diag.cardinality == "M:N" and not allow_many_to_many:
            # Still return True so composite-key discovery can inspect & resolve this M:N pair!
            return True
        return True
    # Reject mode upgrade if it introduces new fan-out where none existed before.
    if candidate_diag.fan_out_detected and not current_diag.fan_out_detected:
        return False
    if candidate_diag.cardinality == "M:N" and current_diag.cardinality != "M:N":
        return False
    return True


def _pick_best_single_key_mode(
    l_prof: _ColumnKeyProfile,
    r_prof: _ColumnKeyProfile,
    *,
    left_id: str,
    right_id: str,
    join_type: Literal["left", "inner"],
    allow_many_to_many: bool,
    allow_canonical: bool = True,
) -> tuple[KeyMatchMode, LinkDiagnostics]:
    """Evaluate exact, normalized, and (safe) canonical modes for one key column pair."""
    exact_left = {(k,): v for k, v in l_prof.exact_counts.items()}
    exact_right = {(k,): v for k, v in r_prof.exact_counts.items()}
    norm_left = {(k,): v for k, v in l_prof.norm_counts.items()}
    norm_right = {(k,): v for k, v in r_prof.norm_counts.items()}
    exact_matched = _matched_left_rows(exact_left, exact_right)
    norm_matched = _matched_left_rows(norm_left, norm_right)
    exact_diag = _diagnostics_from_key_counts(
        left_id=left_id,
        right_id=right_id,
        join_type=join_type,
        left_rows=l_prof.total_rows,
        left_counts={(k,): v for k, v in l_prof.exact_counts.items()},
        left_null_rows=l_prof.null_rows,
        right_rows=r_prof.total_rows,
        right_counts={(k,): v for k, v in r_prof.exact_counts.items()},
        right_null_rows=r_prof.null_rows,
        exact_matched_rows=exact_matched,
    )
    best_mode: KeyMatchMode = "exact"
    best_diag = exact_diag

    norm_diag = _diagnostics_from_key_counts(
        left_id=left_id,
        right_id=right_id,
        join_type=join_type,
        left_rows=l_prof.total_rows,
        left_counts={(k,): v for k, v in l_prof.norm_counts.items()},
        left_null_rows=l_prof.null_rows,
        right_rows=r_prof.total_rows,
        right_counts={(k,): v for k, v in r_prof.norm_counts.items()},
        right_null_rows=r_prof.null_rows,
        exact_matched_rows=exact_matched,
    )
    if _should_upgrade_mode(best_diag, norm_diag, allow_many_to_many=allow_many_to_many):
        best_mode = "normalized"
        best_diag = norm_diag

    name_sim = _name_similarity(
        _tokenize_attribute_name(l_prof.attr.original_name),
        _tokenize_attribute_name(r_prof.attr.original_name),
    )
    if (
        allow_canonical
        and l_prof.canon_safe
        and r_prof.canon_safe
        and _canonical_pair_semantically_eligible(l_prof.attr, r_prof.attr, name_sim)
    ):
        # Never allow canonicalization to collapse distinct keys on the right (lookup) side
        # when right keys were unique before.
        right_collapsed = len(r_prof.canon_counts) < len(r_prof.norm_counts)
        if not right_collapsed:
            canon_diag = _diagnostics_from_key_counts(
                left_id=left_id,
                right_id=right_id,
                join_type=join_type,
                left_rows=l_prof.total_rows,
                left_counts={(k,): v for k, v in l_prof.canon_counts.items()},
                left_null_rows=l_prof.null_rows,
                right_rows=r_prof.total_rows,
                right_counts={(k,): v for k, v in r_prof.canon_counts.items()},
                right_null_rows=r_prof.null_rows,
                extra_warnings=(
                    "Canonical ID core matching applied on join keys (prefixes/leading zeros "
                    "normalized for matching only; raw key values preserved untouched).",
                ),
                exact_matched_rows=exact_matched,
                normalized_matched_rows=norm_matched,
                applied_canonical=True,
            )
            if _should_upgrade_mode(best_diag, canon_diag, allow_many_to_many=allow_many_to_many):
                best_mode = "canonical"
                best_diag = canon_diag

    return best_mode, best_diag


def _evaluate_explicit_composite_modes(
    catalog: FabricCatalog,
    left_target: _TargetInfo,
    right_target: _TargetInfo,
    left_attrs: Sequence[AttributeProfile],
    right_attrs: Sequence[AttributeProfile],
    *,
    join_type: Literal["left", "inner"],
    allow_many_to_many: bool,
    allow_canonical: bool = True,
    key_profile_cache: dict[tuple[str, str], _ColumnKeyProfile] | None = None,
) -> tuple[tuple[KeyMatchMode, ...], LinkDiagnostics]:
    """Select the cleanest match modes across a 1..K column key tuple without adding fan-out."""
    n_keys = len(left_attrs)
    cache = key_profile_cache if key_profile_cache is not None else {}

    def _get_prof(target: _TargetInfo, attr: AttributeProfile) -> _ColumnKeyProfile:
        ck = (target.target_id, attr.column_name)
        if ck not in cache:
            cache[ck] = _fetch_column_key_profile(
                catalog, target.relation_name, attr, target.row_count
            )
        return cache[ck]

    if n_keys == 1:
        l_prof = _get_prof(left_target, left_attrs[0])
        r_prof = _get_prof(right_target, right_attrs[0])
        mode, diag = _pick_best_single_key_mode(
            l_prof,
            r_prof,
            left_id=left_target.target_id,
            right_id=right_target.target_id,
            join_type=join_type,
            allow_many_to_many=allow_many_to_many,
            allow_canonical=allow_canonical,
        )
        return (mode,), diag

    left_col_names = tuple(a.column_name for a in left_attrs)
    right_col_names = tuple(a.column_name for a in right_attrs)

    def _run_modes(modes: tuple[KeyMatchMode, ...]) -> LinkDiagnostics:
        l_rows, l_cnt, l_null = _fetch_composite_key_counts(
            catalog, left_target.relation_name, left_col_names, column_modes=modes
        )
        r_rows, r_cnt, r_null = _fetch_composite_key_counts(
            catalog, right_target.relation_name, right_col_names, column_modes=modes
        )
        extra = (
            (
                "Canonical ID core matching applied on join keys (prefixes/leading zeros "
                "normalized for matching only; raw key values preserved untouched).",
            )
            if "canonical" in modes
            else ()
        )
        exact_matched, norm_matched = _composite_tier_matched_rows(
            catalog,
            left_target.relation_name,
            left_col_names,
            right_target.relation_name,
            right_col_names,
            modes,
        )
        return _diagnostics_from_key_counts(
            left_id=left_target.target_id,
            right_id=right_target.target_id,
            join_type=join_type,
            left_rows=l_rows,
            left_counts=l_cnt,
            left_null_rows=l_null,
            right_rows=r_rows,
            right_counts=r_cnt,
            right_null_rows=r_null,
            extra_warnings=extra,
            exact_matched_rows=exact_matched,
            normalized_matched_rows=norm_matched,
            applied_canonical="canonical" in modes,
        )

    best_modes: tuple[KeyMatchMode, ...] = ("exact",) * n_keys
    best_diag = _run_modes(best_modes)

    norm_modes: tuple[KeyMatchMode, ...] = ("normalized",) * n_keys
    norm_diag = _run_modes(norm_modes)
    if _should_upgrade_mode(best_diag, norm_diag, allow_many_to_many=allow_many_to_many):
        best_modes = norm_modes
        best_diag = norm_diag

    if allow_canonical:
        # Enable canonical mode per column only where safe and beneficial.
        proposed: list[KeyMatchMode] = []
        any_canonical = False
        for la, ra in zip(left_attrs, right_attrs, strict=True):
            lp = _get_prof(left_target, la)
            rp = _get_prof(right_target, ra)
            col_mode, _ = _pick_best_single_key_mode(
                lp,
                rp,
                left_id=left_target.target_id,
                right_id=right_target.target_id,
                join_type=join_type,
                allow_many_to_many=True,
                allow_canonical=True,
            )
            if col_mode == "canonical":
                proposed.append("canonical")
                any_canonical = True
            else:
                proposed.append("normalized" if "normalized" in best_modes else col_mode)
        if any_canonical:
            canon_modes = tuple(proposed)
            canon_diag = _run_modes(canon_modes)
            if _should_upgrade_mode(best_diag, canon_diag, allow_many_to_many=allow_many_to_many):
                best_modes = canon_modes
                best_diag = canon_diag

    return best_modes, best_diag


def _plan_entity_link_internal(
    catalog: FabricCatalog,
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
    allow_canonical: bool = True,
    right_prefix: str | None = None,
) -> tuple[dict[str, Any], EntityLinkSpec, tuple[KeyMatchMode, ...]]:
    if left_id == right_id:
        raise SchemaAlignmentError("left_id and right_id must be distinct targets.")
    if join_type not in ("left", "inner"):
        raise SchemaAlignmentError(
            f"Unsupported join_type: {join_type!r} (expected 'left'/'inner')."
        )

    left_target = _resolve_target(catalog, left_id)
    right_target = _resolve_target(catalog, right_id)

    if (left_keys is None) != (right_keys is None):
        raise SchemaAlignmentError(
            "Provide both left_keys and right_keys together, "
            "or omit both for automatic key discovery."
        )

    default_base = (
        f"linked_{_slugify_prefix(left_target.target_id)[:20]}_"
        f"{_slugify_prefix(right_target.target_id)[:20]}"
    )
    resolved_view_id, auto_decisions = _allocate_view_id(
        catalog,
        view_id,
        default_base,
        replace_existing=replace_existing,
    )
    resolved_title = (
        title.strip()
        if (title is not None and title.strip())
        else f"Linked: {left_target.title} + {right_target.title}"
    )

    key_profile_cache: dict[tuple[str, str], _ColumnKeyProfile] = {}

    def _get_col_prof(target: _TargetInfo, attr: AttributeProfile) -> _ColumnKeyProfile:
        ck = (target.target_id, attr.column_name)
        if ck not in key_profile_cache:
            key_profile_cache[ck] = _fetch_column_key_profile(
                catalog, target.relation_name, attr, target.row_count
            )
        return key_profile_cache[ck]

    evaluated_candidates: list[_EvaluatedLinkCandidate] = []
    chosen: _EvaluatedLinkCandidate | None = None

    if left_keys is not None and right_keys is not None:
        if not left_keys or len(left_keys) != len(right_keys):
            raise SchemaAlignmentError(
                "left_keys and right_keys must be non-empty and have matching lengths."
            )
        l_attrs = tuple(_resolve_target_attribute(left_target, k) for k in left_keys)
        r_attrs = tuple(_resolve_target_attribute(right_target, k) for k in right_keys)
        modes, diag = _evaluate_explicit_composite_modes(
            catalog,
            left_target,
            right_target,
            l_attrs,
            r_attrs,
            join_type=join_type,
            allow_many_to_many=allow_many_to_many,
            allow_canonical=allow_canonical,
            key_profile_cache=key_profile_cache,
        )
        chosen = _EvaluatedLinkCandidate(
            left_keys=tuple(a.column_name for a in l_attrs),
            right_keys=tuple(a.column_name for a in r_attrs),
            column_modes=modes,
            diagnostics=diag,
            score=_score_link_candidate(l_attrs, r_attrs, modes, diag),
        )
        evaluated_candidates.append(chosen)
    else:
        left_primaries = _select_candidate_columns(
            left_target.attributes, predicate=_is_primary_link_candidate, limit=20
        )
        right_primaries = _select_candidate_columns(
            right_target.attributes, predicate=_is_primary_link_candidate, limit=20
        )

        # Stage 1: Evaluate all single-key pairs from cached column profiles.
        single_candidates: list[_EvaluatedLinkCandidate] = []
        for la in left_primaries:
            lp = _get_col_prof(left_target, la)
            for ra in right_primaries:
                rp = _get_col_prof(right_target, ra)
                mode, diag = _pick_best_single_key_mode(
                    lp,
                    rp,
                    left_id=left_target.target_id,
                    right_id=right_target.target_id,
                    join_type=join_type,
                    allow_many_to_many=allow_many_to_many,
                    allow_canonical=allow_canonical,
                )
                if diag.left_matched_rows > 0:
                    score = _score_link_candidate((la,), (ra,), (mode,), diag)
                    single_candidates.append(
                        _EvaluatedLinkCandidate(
                            left_keys=(la.column_name,),
                            right_keys=(ra.column_name,),
                            column_modes=(mode,),
                            diagnostics=diag,
                            score=score,
                        )
                    )

        single_candidates.sort(key=lambda c: (-c.score, c.left_keys, c.right_keys))
        evaluated_candidates.extend(single_candidates)

        # Stage 2: When single-key candidates show 1:N or M:N fan-out,
        # probe 2-column composite keys.
        fan_out_singles = [
            c for c in single_candidates[:6] if c.diagnostics.cardinality in ("1:N", "M:N")
        ]
        if fan_out_singles:
            left_secondaries = _select_candidate_columns(
                left_target.attributes, predicate=_is_secondary_link_candidate, limit=16
            )
            right_secondaries = _select_candidate_columns(
                right_target.attributes, predicate=_is_secondary_link_candidate, limit=16
            )
            left_attr_by_col = {a.column_name: a for a in left_target.attributes}
            right_attr_by_col = {a.column_name: a for a in right_target.attributes}

            # Pre-identify promising secondary pairs with non-zero overlap.
            secondary_pairs: list[tuple[float, AttributeProfile, AttributeProfile]] = []
            for la2 in left_secondaries:
                lp2 = _get_col_prof(left_target, la2)
                for ra2 in right_secondaries:
                    rp2 = _get_col_prof(right_target, ra2)
                    norm_inter = len(set(lp2.norm_counts) & set(rp2.norm_counts))
                    if norm_inter == 0:
                        continue
                    denom = min(len(lp2.norm_counts), len(rp2.norm_counts))
                    ov = norm_inter / denom if denom > 0 else 0.0
                    nsim = _name_similarity(
                        _tokenize_attribute_name(la2.original_name),
                        _tokenize_attribute_name(ra2.original_name),
                    )
                    if ov >= 0.25 or nsim >= 0.45:
                        secondary_pairs.append((ov + 0.5 * nsim, la2, ra2))
            secondary_pairs.sort(key=lambda t: (-t[0], t[1].column_name, t[2].column_name))
            secondary_pairs = secondary_pairs[:16]

            for base in fan_out_singles:
                l_k1 = base.left_keys[0]
                r_k1 = base.right_keys[0]
                la1 = left_attr_by_col[l_k1]
                ra1 = right_attr_by_col[r_k1]

                for _, la2, ra2 in secondary_pairs:
                    if la2.column_name == l_k1 or ra2.column_name == r_k1:
                        continue
                    comp_modes, comp_diag = _evaluate_explicit_composite_modes(
                        catalog,
                        left_target,
                        right_target,
                        (la1, la2),
                        (ra1, ra2),
                        join_type=join_type,
                        allow_many_to_many=allow_many_to_many,
                        allow_canonical=allow_canonical,
                        key_profile_cache=key_profile_cache,
                    )
                    if comp_diag.left_matched_rows == 0:
                        continue
                    # Only prefer composite key when it genuinely improves cardinality / fan-out.
                    if _cardinality_tier(comp_diag.cardinality) > _cardinality_tier(
                        base.diagnostics.cardinality
                    ):
                        comp_score = _score_link_candidate(
                            (la1, la2), (ra1, ra2), comp_modes, comp_diag
                        )
                        evaluated_candidates.append(
                            _EvaluatedLinkCandidate(
                                left_keys=(l_k1, la2.column_name),
                                right_keys=(r_k1, ra2.column_name),
                                column_modes=comp_modes,
                                diagnostics=comp_diag,
                                score=comp_score,
                                single_key_upgrade_from=(
                                    l_k1,
                                    r_k1,
                                    base.diagnostics.cardinality,
                                ),
                            )
                        )

        evaluated_candidates.sort(
            key=lambda c: (-c.score, len(c.left_keys), c.left_keys, c.right_keys)
        )
        if evaluated_candidates:
            chosen = evaluated_candidates[0]
        else:
            # No overlapping keys found: pick most plausible fallback pair for empty diagnostics.
            if not left_target.attributes or not right_target.attributes:
                raise SchemaAlignmentError(
                    "Both targets must have at least one attribute to plan an entity link."
                )
            fallback_l = left_primaries[0] if left_primaries else left_target.attributes[0]
            fallback_r = right_primaries[0] if right_primaries else right_target.attributes[0]
            best_fallback_sim = -1.0
            for la in (left_primaries or left_target.attributes)[:10]:
                for ra in (right_primaries or right_target.attributes)[:10]:
                    sim = _name_similarity(
                        _tokenize_attribute_name(la.original_name),
                        _tokenize_attribute_name(ra.original_name),
                    )
                    if sim > best_fallback_sim:
                        best_fallback_sim = sim
                        fallback_l, fallback_r = la, ra
            empty_modes: tuple[KeyMatchMode, ...] = ("exact",)
            empty_diag = _preview_entity_link_with_modes(
                catalog,
                EntityLinkSpec(
                    view_id=resolved_view_id,
                    title=resolved_title,
                    left_id=left_target.target_id,
                    right_id=right_target.target_id,
                    left_keys=(fallback_l.column_name,),
                    right_keys=(fallback_r.column_name,),
                    join_type=join_type,
                    normalize_keys=False,
                    right_prefix=right_prefix,
                    allow_many_to_many=allow_many_to_many,
                ),
                column_modes=empty_modes,
            )
            chosen = _EvaluatedLinkCandidate(
                left_keys=(fallback_l.column_name,),
                right_keys=(fallback_r.column_name,),
                column_modes=empty_modes,
                diagnostics=empty_diag,
                score=-1.0,
            )

    assert chosen is not None
    uses_canonical = "canonical" in chosen.column_modes
    uses_normalized = uses_canonical or ("normalized" in chosen.column_modes)
    key_match_mode: KeyMatchMode = (
        "canonical" if uses_canonical else ("normalized" if uses_normalized else "exact")
    )

    spec = EntityLinkSpec(
        view_id=resolved_view_id,
        title=resolved_title,
        left_id=left_target.target_id,
        right_id=right_target.target_id,
        left_keys=chosen.left_keys,
        right_keys=chosen.right_keys,
        join_type=join_type,
        normalize_keys=uses_normalized,
        right_prefix=right_prefix,
        allow_many_to_many=allow_many_to_many,
    )

    diag = chosen.diagnostics
    if diag.cardinality == "empty":
        auto_decisions.append(
            f"No overlapping key values found between '{left_target.target_id}' "
            f"and '{right_target.target_id}'."
        )
    else:
        if chosen.single_key_upgrade_from is not None:
            orig_l, orig_r, orig_card = chosen.single_key_upgrade_from
            auto_decisions.append(
                f"Upgraded single key ({orig_l} <-> {orig_r}, cardinality {orig_card}) to "
                f"2-column composite key ({', '.join(chosen.left_keys)}) <-> "
                f"({', '.join(chosen.right_keys)}), resolving to {diag.cardinality}."
            )
        elif left_keys is None:
            auto_decisions.append(
                f"Auto-selected join key ({', '.join(chosen.left_keys)}) <-> "
                f"({', '.join(chosen.right_keys)}) ({diag.cardinality}, "
                f"{round(diag.left_coverage_ratio * 100, 1)}% left rows matched)."
            )

        if uses_canonical:
            auto_decisions.append(
                "Enabled canonical ID core matching (strips prefixes/leading zeros for matching "
                "only; raw key values remain unchanged)."
            )
        elif uses_normalized:
            auto_decisions.append(
                "Enabled normalize_keys=True (trim/lowercase increased key match "
                "overlap without introducing fan-out)."
            )

    mn_cap_exceeded = diag.cardinality == "M:N" and diag.result_rows > MAX_MN_MATERIALIZED_ROWS
    if mn_cap_exceeded:
        auto_decisions.append(
            f"Blocked M:N Cartesian fan-out ({diag.left_rows} -> {diag.result_rows:,} rows "
            f"exceeds the {MAX_MN_MATERIALIZED_ROWS:,}-row M:N safety cap); select a more "
            "specific entity or composite join key."
        )
    elif diag.cardinality == "M:N" and not allow_many_to_many:
        auto_decisions.append(
            "Blocked by M:N fan-out guardrail; set allow_many_to_many=True to override explicitly."
        )

    can_materialize = (
        diag.cardinality != "empty"
        and not mn_cap_exceeded
        and (diag.cardinality != "M:N" or allow_many_to_many)
    )

    lhs_label = ", ".join(chosen.left_keys)
    rhs_label = ", ".join(chosen.right_keys)
    pct = round(diag.left_coverage_ratio * 100)
    mode_tag = f" · {key_match_mode} keys" if key_match_mode != "exact" else ""
    summary = f"{lhs_label} <-> {rhs_label} · {diag.cardinality} · {pct}% matched{mode_tag}"

    top_candidates_summary = [
        {
            "left_keys": list(c.left_keys),
            "right_keys": list(c.right_keys),
            "key_match_mode": (
                "canonical"
                if "canonical" in c.column_modes
                else ("normalized" if "normalized" in c.column_modes else "exact")
            ),
            "cardinality": c.diagnostics.cardinality,
            "left_coverage_ratio": round(c.diagnostics.left_coverage_ratio, 4),
            "fan_out_detected": c.diagnostics.fan_out_detected,
        }
        for c in evaluated_candidates[:5]
    ]

    plan: dict[str, Any] = {
        "view_id": resolved_view_id,
        "title": resolved_title,
        "spec": spec.model_dump(mode="json"),
        "diagnostics": diag.model_dump(mode="json"),
        "key_match_mode": key_match_mode,
        "canonicalize_keys": uses_canonical,
        "summary": summary,
        "auto_decisions": auto_decisions,
        "can_materialize": can_materialize,
        "mn_cap_exceeded": mn_cap_exceeded,
        "max_mn_result_rows": MAX_MN_MATERIALIZED_ROWS,
        "candidates": top_candidates_summary,
    }
    return plan, spec, chosen.column_modes


def plan_entity_link(
    catalog: FabricCatalog,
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
    """Plan an auto-preconditioned entity link with key & mode discovery."""
    plan, _, _ = _plan_entity_link_internal(
        catalog,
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
    return plan


def create_auto_linked_view(
    catalog: FabricCatalog,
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
    """Plan and materialize an auto-preconditioned entity-linked view with all safety guardrails."""
    allow_canonical = True if canonicalize_keys is None else bool(canonicalize_keys)
    _, spec, column_modes = _plan_entity_link_internal(
        catalog,
        left_id,
        right_id,
        view_id=view_id,
        title=title,
        left_keys=left_keys,
        right_keys=right_keys,
        join_type=join_type,
        allow_many_to_many=allow_many_to_many,
        replace_existing=replace_existing,
        allow_canonical=allow_canonical,
        right_prefix=right_prefix,
    )
    if canonicalize_keys is True:
        column_modes = ("canonical",) * len(spec.left_keys)
        spec = spec.model_copy(update={"normalize_keys": True})
    return _create_linked_view_with_modes(
        catalog,
        spec,
        column_modes=column_modes,
        max_mn_result_rows=max_mn_result_rows,
    )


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


def compute_entity_overlap_upset(
    catalog: FabricCatalog,
    dataset_ids: Sequence[str] | None = None,
    max_datasets: int = 6,
) -> dict[str, Any]:
    """Compute an UpSet-style exclusive-intersection partition of entity IDs across datasets.

    Each dataset contributes the distinct values of its best identifier-like key column.
    IDs are compared using canonical ID cores only if canonicalization causes no
    within-dataset collisions; otherwise trimmed/lowercased tokens, otherwise exact values.
    Intersection counts are an exclusive set partition of the union (nothing is merged
    silently beyond the reported ``match_mode``).
    """
    if dataset_ids is None:
        records = list(catalog.list_datasets())
    else:
        records = [catalog.get_dataset(ds_id) for ds_id in dict.fromkeys(dataset_ids)]

    selected: list[tuple[DatasetRecord, AttributeProfile]] = []
    for ds in records:
        key_attrs = _select_candidate_columns(
            [
                a
                for a in ds.attributes
                if a.is_candidate_key or a.role == "identifier" or a.logical_type == "identifier"
            ],
            predicate=_is_primary_link_candidate,
            limit=1,
        )
        if key_attrs:
            selected.append((ds, key_attrs[0]))
        if len(selected) >= max(0, max_datasets):
            break

    raw_values: list[set[str]] = []
    for ds, attr in selected:
        quoted_rel = quote_ident(ds.table_name)
        quoted_col = quote_ident(attr.column_name)
        rows = catalog.connection.execute(
            f"SELECT DISTINCT CAST({quoted_col} AS TEXT) AS k "  # noqa: S608
            f"FROM {quoted_rel} WHERE {quoted_col} IS NOT NULL"
        ).fetchall()
        raw_values.append({str(r["k"]) for r in rows})

    def _collides(normalizer: Any) -> bool:
        return any(len({normalizer(v) for v in vals}) < len(vals) for vals in raw_values)

    def _normalize_normalized(value: str) -> str:
        return value.strip().lower()

    match_mode: Literal["canonical", "normalized", "exact"]
    if not _collides(_canonical_id_core):
        match_mode, normalizer = "canonical", _canonical_id_core
    elif not _collides(_normalize_normalized):
        match_mode, normalizer = "normalized", _normalize_normalized
    else:
        match_mode, normalizer = "exact", str

    membership: dict[str, set[int]] = {}
    display: dict[str, str] = {}
    entity_sets: list[set[str]] = []
    for idx, vals in enumerate(raw_values):
        tokens = set()
        for val in vals:
            token = normalizer(val)
            tokens.add(token)
            membership.setdefault(token, set()).add(idx)
            if token not in display or val < display[token]:
                display[token] = val
        entity_sets.append(tokens)

    regions: dict[tuple[int, ...], list[str]] = {}
    for token, members in membership.items():
        regions.setdefault(tuple(sorted(members)), []).append(token)

    intersections: list[dict[str, Any]] = []
    for members, tokens in regions.items():
        intersections.append(
            {
                "dataset_ids": [selected[i][0].dataset_id for i in members],
                "count": len(tokens),
                "degree": len(members),
                "sample_entities": sorted(display[t] for t in tokens)[:_MAX_UNMATCHED_SAMPLES],
            }
        )
    intersections.sort(key=lambda r: (-r["count"], -r["degree"], r["dataset_ids"]))

    return {
        "datasets": [
            {
                "dataset_id": ds.dataset_id,
                "name": ds.name,
                "key_column": attr.column_name,
                "distinct_entities": len(entity_sets[i]),
            }
            for i, (ds, attr) in enumerate(selected)
        ],
        "match_mode": match_mode,
        "total_union_entities": len(membership),
        "intersections": intersections[:16],
    }
