"""The validator: every intent field checked against the registry, in plain Python.

It returns typed issues (never raises for a bad intent) and, when the intent is valid,
a `QueryPlan` the SQL builder compiles. All of the plan's identifiers come from the
registry and every value is already converted to the field's Python type.
"""

from __future__ import annotations

import re
from collections import Counter, deque
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Literal

from askwell.core.dates import naive_utc, resolve_relative
from askwell.core.features import ALL, Features
from askwell.core.intent import (
    COMPARISON_OPS,
    AggregateOf,
    Computed,
    ComputedPart,
    Condition,
    DaysBetween,
    FieldExpr,
    FilterGroup,
    GroupBy,
    HasFilter,
    Having,
    Intent,
    Metric,
    PerStage,
    RankWithin,
    Scalar,
)
from askwell.core.registry import (
    NUMERIC_TYPES,
    TEMPORAL_TYPES,
    EntityDef,
    FieldDef,
    FieldType,
    Registry,
    Relationship,
    enabled_links,
    link_shown,
)

MAX_HOPS = 3
DEFAULT_ROW_CAP = 1000
MAX_SERIES = 4
PERIOD_LABEL = "period"

ErrorCode = Literal[
    "draft_registry",
    "intent_shape",
    "unknown_entity",
    "unknown_field",
    "hidden_field",
    "unreachable_field",
    "ambiguous_path",
    "fan_out",
    "one_to_many_join",
    "not_filterable",
    "not_aggregatable",
    "aggregate_type",
    "operator_type",
    "value_type",
    "value_shape",
    "value_not_allowed",
    "ambiguous_value",
    "column_comparison_type",
    "empty_in",
    "reversed_between",
    "date_range_field_type",
    "date_range_duplicate",
    "invalid_date_range",
    "grain_type",
    "having_without_group_by",
    "having_type",
    "unknown_metric",
    "invalid_alias",
    "duplicate_alias",
    "alias_collision",
    "invalid_order_by",
    "limit_out_of_range",
    "placeholder_reason",
    "ratio_ref",
    "ratio_shape",
    "series_shape",
    "series_date_field",
    "unknown_link",
    "feature_off",
    "computed_type",
    "duration_type",
    "has_link",
    "vs_aggregate_scope",
    "median_misuse",
    "percentile_misuse",
    "per_misuse",
    "calc_shape",
    "calc_ref",
    "related_misuse",
    "share_misuse",
    "rank_misuse",
]

_ALIAS = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_ORDERABLE: frozenset[str] = NUMERIC_TYPES | TEMPORAL_TYPES
_RANGE_OPS: frozenset[str] = frozenset({"gt", "gte", "lt", "lte", "between"})
_PLACEHOLDER_REASONS: frozenset[str] = frozenset(
    {"", "none", "null", "n/a", "na", "-", "unknown", "no reason"}
)

Value = int | float | str | bool | date | datetime

_OP_WORDS = {"multiply": "times", "subtract": "minus", "add": "plus"}
_RELATED_AGGS: frozenset[str] = frozenset({"count", "sum"})
NOW = "now"


@dataclass(frozen=True)
class Issue:
    code: ErrorCode
    location: str
    message: str


@dataclass(frozen=True)
class JoinStep:
    """JOIN `table` AS `alias` ON `parent_alias`.`parent_column` = `alias`.`column`.

    Always a many-to-one step: the parent row references exactly one row here."""

    alias: str
    parent_alias: str
    parent_column: str
    table: str
    db_schema: str | None
    column: str


@dataclass(frozen=True)
class ResolvedField:
    alias: str  # table alias in the query
    entity: str
    name: str  # field slug
    column: str
    type: FieldType
    is_base: bool
    # The named link the join took, when the reference named one (`entity@link.field`).
    link: str | None = None
    # A text column that holds only numbers, read as a number (see FieldDef.text_number).
    text_number: bool = False
    # A computed value: `expr` is multiply, subtract, add or days_between over `parts`
    # (for days_between to now, one part and `now`). `name` is then its label, and
    # `alias` and `column` are unused.
    expr: str | None = None
    parts: tuple[ResolvedField, ...] = ()
    now: datetime | None = None

    @property
    def label(self) -> str:
        if self.expr is not None or self.is_base:
            return self.name
        if self.link is not None:
            return f"{self.entity}_{self.link}__{self.name}"
        return f"{self.entity}__{self.name}"

    @property
    def key(self) -> tuple[str, ...]:
        if self.expr is not None:
            ends = (NOW,) if self.now is not None else ()
            return (f"={self.expr}", *(k for part in self.parts for k in (*part.key, "|")), *ends)
        # The same field reached through two named links is two different values.
        if self.link is None:
            return (self.entity, self.name)
        return (self.entity, self.name, self.link)


@dataclass(frozen=True)
class Predicate:
    field: ResolvedField
    op: str
    values: tuple[Value, ...] = ()
    other: ResolvedField | None = None
    # Compared with this aggregate (avg, min, max) of `field` over the base-entity rows
    # that `scope` selects, instead of with `values`.
    of: str | None = None
    scope: tuple[Predicate | PredicateGroup, ...] = ()


@dataclass(frozen=True)
class PredicateGroup:
    mode: Literal["any_of", "all_of"]
    predicates: tuple[Predicate, ...]


@dataclass(frozen=True)
class PlanExists:
    """EXISTS (or, with `none`, NOT EXISTS) a row of `table` AS `alias` that matches
    `where` and whose `link_alias`.`column` is the outer base row's `parent_column`.
    `joins` are its own many-to-one joins: toward the base entity when it is more than
    one link away, and for fields of `where` on other entities."""

    none: bool
    table: str
    db_schema: str | None
    alias: str
    link_alias: str
    column: str
    parent_column: str
    joins: tuple[JoinStep, ...]
    where: tuple[Predicate, ...]


WhereItem = Predicate | PredicateGroup | PlanExists


@dataclass(frozen=True)
class PlanRelated:
    """A keep-zero total: `agg` of `field` (or of rows) over the related rows `rows`
    selects, one total per base row. `rows` holds the related table, its own joins and
    conditions, and the link to the base row; its `none` is unused."""

    rows: PlanExists
    field: ResolvedField | None


@dataclass(frozen=True)
class PlanMetric:
    label: str
    agg: str
    field: ResolvedField | None
    distinct: bool
    where: tuple[Predicate, ...] = ()
    numerator: str | None = None  # ratio only: metric labels
    denominator: str | None = None
    as_percent: bool = False
    per_field: str | None = None
    # Set on a keep-zero total, which then has no `field` or `where` of its own.
    related: PlanRelated | None = None
    # calc only: add, subtract, multiply or divide, and the labels of its two metrics.
    op: str | None = None
    left: str | None = None
    right: str | None = None
    # share only: the label of the metric it divides, and the labels of the groups whose
    # rows make up its total (none: all rows).
    of: str | None = None
    within: tuple[str, ...] = ()
    percentile: float | None = None


@dataclass(frozen=True)
class PlanGroup:
    label: str
    field: ResolvedField
    grain: str | None
    # Set when `field` is its entity's label: the entity's key, grouped with it so two
    # things that share a name stay apart. Returned too, unless the key is hidden.
    key: ResolvedField | None = None
    key_shown: bool = True


@dataclass(frozen=True)
class PlanHaving:
    metric: str  # metric label
    op: str
    values: tuple[float, ...]


@dataclass(frozen=True)
class PlanPer:
    group_by: tuple[PlanGroup, ...]
    metrics: tuple[PlanMetric, ...]
    having: tuple[PlanHaving, ...]


@dataclass(frozen=True)
class PlanOrder:
    label: str | None  # a metric or group label
    field: ResolvedField | None  # row_list: any reachable field
    direction: Literal["asc", "desc"]


@dataclass(frozen=True)
class PlanRank:
    """The first `limit` rows of each group, in `order_by` order. A grouped_summary's
    groups are the group labels `within`; a row list's are the values of `fields` (a
    label's key first, so two things that share a name stay apart)."""

    within: tuple[str, ...]
    fields: tuple[ResolvedField, ...]
    order_by: tuple[PlanOrder, ...]
    limit: int


@dataclass(frozen=True)
class PlanSeries:
    label: str
    metric: PlanMetric
    date_field: ResolvedField
    where: tuple[Predicate, ...]  # its own conditions, then the period on its date field


@dataclass(frozen=True)
class QueryPlan:
    intent_type: str
    base_entity: str
    base_table: str
    base_schema: str | None
    base_alias: str
    joins: tuple[JoinStep, ...]
    select: tuple[ResolvedField, ...]
    metrics: tuple[PlanMetric, ...]
    where: tuple[Predicate | PredicateGroup | PlanExists, ...]
    group_by: tuple[PlanGroup, ...]
    having: tuple[PlanHaving, ...]
    order_by: tuple[PlanOrder, ...]
    limit: int | None
    grain: str | None = None  # date_series only
    series: tuple[PlanSeries, ...] = ()
    # row_list: the base entity's key, ordered after the intent's own order_by so rows
    # that tie come back in one order on every engine.
    tiebreak: tuple[ResolvedField, ...] = ()
    per: PlanPer | None = None
    rank: PlanRank | None = None


@dataclass
class ValidationResult:
    issues: list[Issue] = field(default_factory=list[Issue])
    plan: QueryPlan | None = None
    refusal_reason: str | None = None

    @property
    def ok(self) -> bool:
        return not self.issues

    @property
    def codes(self) -> list[str]:
        return [issue.code for issue in self.issues]


@dataclass(frozen=True)
class _Edge:
    rel: int
    src: str
    dst: str
    src_field: str
    dst_field: str
    down: bool  # True: one-to-many (src is the "one" side)


def _adjacency(registry: Registry) -> dict[str, list[_Edge]]:
    adjacency: dict[str, list[_Edge]] = {slug: [] for slug in registry.entities}
    for index, rel in enumerate(registry.relationships):
        if rel.from_entity == rel.to_entity:
            continue  # self-references cannot be expressed without self-joins
        adjacency[rel.from_entity].append(
            _Edge(index, rel.from_entity, rel.to_entity, rel.from_field, rel.to_field, False)
        )
        adjacency[rel.to_entity].append(
            _Edge(index, rel.to_entity, rel.from_entity, rel.to_field, rel.from_field, True)
        )
    return adjacency


@dataclass(frozen=True)
class _PathInfo:
    hops: int
    count: int  # number of distinct shortest paths
    path: tuple[_Edge, ...]  # valid only when count == 1


def _shortest_paths(registry: Registry, base: str) -> dict[str, _PathInfo]:
    adjacency = _adjacency(registry)
    dist: dict[str, int] = {base: 0}
    count: dict[str, int] = {base: 1}
    pred: dict[str, _Edge] = {}
    queue: deque[str] = deque([base])
    while queue:
        node = queue.popleft()
        if dist[node] == MAX_HOPS:
            continue
        for edge in adjacency[node]:
            nxt = edge.dst
            if nxt not in dist:
                dist[nxt] = dist[node] + 1
                count[nxt] = count[node]
                pred[nxt] = edge
                queue.append(nxt)
            elif dist[nxt] == dist[node] + 1:
                count[nxt] += count[node]
    out: dict[str, _PathInfo] = {}
    for node, hops in dist.items():
        path: list[_Edge] = []
        if count[node] == 1:
            cursor = node
            while cursor != base:
                edge = pred[cursor]
                path.append(edge)
                cursor = edge.src
            path.reverse()
        out[node] = _PathInfo(hops, count[node], tuple(path))
    return out


class _Validator:
    def __init__(
        self,
        intent: Intent,
        registry: Registry,
        now: datetime,
        row_cap: int,
        features: Features = ALL,
        prefix: str = "t",
    ) -> None:
        self.features = features
        # Table aliases are `<prefix>0` (the base), `<prefix>1`...; a subquery's
        # validator takes its own prefix so its aliases never meet the outer query's.
        self.prefix = prefix
        self.base_alias = f"{prefix}0"
        self.intent = intent
        self.registry = enabled_links(registry, features)
        self.now = now
        self.row_cap = row_cap
        self.issues: list[Issue] = []
        self.aggregated = bool(intent.metrics) or intent.intent_type == "date_series"
        self.base = ""
        self.base_def: EntityDef | None = None
        self.paths: dict[str, _PathInfo] = {}
        self.join_aliases: dict[tuple[tuple[int, bool], ...], str] = {}
        self.joins: list[JoinStep] = []
        self.subs: list[_Validator] = []

    def fail(self, code: ErrorCode, location: str, message: str) -> None:
        self.issues.append(Issue(code, location, message))

    def _find_entity(self, name: str) -> str | None:
        lowered = name.lower()
        if lowered in self.registry.entities:
            return lowered
        for slug, entity in self.registry.entities.items():
            if lowered in (alias.lower() for alias in entity.aliases):
                return slug
        return None

    @staticmethod
    def _find_field(entity: EntityDef, name: str) -> str | None:
        lowered = name.lower()
        if lowered in entity.fields:
            return lowered
        for slug, fdef in entity.fields.items():
            if lowered in (alias.lower() for alias in fdef.aliases):
                return slug
        return None

    def _alias_for(self, path: tuple[_Edge, ...]) -> str:
        if not path:
            return self.base_alias
        key = tuple((edge.rel, edge.down) for edge in path)
        if key in self.join_aliases:
            return self.join_aliases[key]
        parent = self._alias_for(path[:-1])
        alias = f"{self.prefix}{len(self.join_aliases) + 1}"
        self.join_aliases[key] = alias
        edge = path[-1]
        src = self.registry.entities[edge.src]
        dst = self.registry.entities[edge.dst]
        self.joins.append(
            JoinStep(
                alias=alias,
                parent_alias=parent,
                parent_column=src.fields[edge.src_field].column,
                table=dst.table,
                db_schema=dst.db_schema,
                column=dst.fields[edge.dst_field].column,
            )
        )
        return alias

    def resolve(self, ref: str, location: str) -> tuple[ResolvedField, FieldDef] | None:
        assert self.base_def is not None
        link: str | None = None
        if "." in ref:
            entity_name, field_name = ref.split(".", 1)
            if "link_roles" in self.features and "@" in entity_name:
                entity_name, link = entity_name.split("@", 1)
            entity_slug = self._find_entity(entity_name)
            if entity_slug is None:
                self.fail("unknown_entity", location, f"no entity {entity_name!r}")
                return None
        else:
            entity_slug, field_name = self.base, ref
        entity = self.registry.entities[entity_slug]
        field_slug = self._find_field(entity, field_name)
        if field_slug is None:
            self.fail("unknown_field", location, f"no field {field_name!r} on {entity_slug}")
            return None
        fdef = entity.fields[field_slug]
        if fdef.hidden:
            self.fail("hidden_field", location, f"{entity_slug}.{field_slug} is hidden")
            return None
        if link is not None:
            path = self._linked_path(entity_slug, link, location)
            if path is None:
                return None
        else:
            info = self.paths.get(entity_slug)
            if info is None:
                self.fail(
                    "unreachable_field",
                    location,
                    f"{entity_slug} has no path from {self.base} within {MAX_HOPS} hops",
                )
                return None
            if info.count > 1:
                self.fail(
                    "ambiguous_path",
                    location,
                    f"{info.count} equally short paths from {self.base} to {entity_slug}"
                    + self._link_hint(entity_slug, field_name),
                )
                return None
            path = info.path
        if any(edge.down for edge in path):
            if self.aggregated:
                self.fail(
                    "fan_out",
                    location,
                    f"joining {self.base} to {entity_slug} crosses a one-to-many edge "
                    "while aggregating, which would double count",
                )
            else:
                self.fail(
                    "one_to_many_join",
                    location,
                    f"{entity_slug} is on the many side of {self.base}; re-base the question",
                )
            return None
        alias = self._alias_for(path)
        text_number = fdef.text_number and "numeric_text" in self.features
        resolved = ResolvedField(
            alias=alias,
            entity=entity_slug,
            name=field_slug,
            column=fdef.column,
            # With the switch off, a text column drafted as numbers is read as the text it is.
            type="text" if fdef.text_number and not text_number else fdef.type,
            is_base=not path,
            link=link,
            text_number=text_number,
        )
        return resolved, fdef

    def _links_into(self, entity_slug: str) -> list[tuple[int, Relationship]]:
        return [
            (index, rel)
            for index, rel in enumerate(self.registry.relationships)
            if rel.to_entity == entity_slug and rel.from_entity != entity_slug
        ]

    def _shown_link_names(self, entity_slug: str) -> list[str]:
        """The names of the links into `entity_slug` that the model may see."""
        return sorted(
            {
                rel.from_field
                for _, rel in self._links_into(entity_slug)
                if link_shown(self.registry, rel)
            }
        )

    def _linked_path(self, entity_slug: str, link: str, location: str) -> tuple[_Edge, ...] | None:
        """The path to `entity_slug` that enters it through the link named `link`: the
        many-to-one relationship whose column is `link`, reached by the one shortest
        path from the base to that column's entity."""
        found: list[tuple[_Edge, ...]] = []
        # A link names the way in to another entity; the base entity has no way in.
        links = [] if entity_slug == self.base else self._links_into(entity_slug)
        for index, rel in links:
            # A link with a hidden column is never named to the model, so naming it is
            # refused exactly as naming one that does not exist.
            if rel.from_field != link.lower() or not link_shown(self.registry, rel):
                continue
            edge = _Edge(index, rel.from_entity, rel.to_entity, rel.from_field, rel.to_field, False)
            if rel.from_entity == self.base:
                found.append((edge,))
                continue
            info = self.paths.get(rel.from_entity)
            if info is not None and info.count == 1 and info.hops < MAX_HOPS:
                found.append((*info.path, edge))
        if len(found) != 1:
            names = self._shown_link_names(entity_slug)
            self.fail(
                "unknown_link",
                location,
                f"no single link {link!r} into {entity_slug} from {self.base}; "
                f"its links: {', '.join(names) or 'none'}",
            )
            return None
        return found[0]

    def _link_hint(self, entity_slug: str, field_name: str) -> str:
        """For an ambiguous path, the links that can name one, when links can be named."""
        if "link_roles" not in self.features:
            return ""
        names = self._shown_link_names(entity_slug)
        if len(names) < 2:
            return ""
        examples = ", ".join(f"{entity_slug}@{name}.{field_name}" for name in names)
        return f"; name the link: {examples}"

    def resolve_expr(self, expr: FieldExpr, loc: str) -> tuple[ResolvedField, FieldDef] | None:
        """A field reference, or a value computed from fields. A computed value reads as
        a number, filterable and aggregatable when its fields are."""
        if isinstance(expr, str):
            return self.resolve(expr, loc)
        if expr.alias is not None and not _ALIAS.match(expr.alias):
            self.fail("invalid_alias", f"{loc}.alias", f"{expr.alias!r} is not a slug")
            return None
        if isinstance(expr, Computed):
            return self._computed(expr, loc)
        return self._duration(expr, loc)

    def _computed(
        self, expr: Computed | ComputedPart, loc: str
    ) -> tuple[ResolvedField, FieldDef] | None:
        """A side that is itself computed (a `ComputedPart`, fields only) makes three
        fields; only one side may be one."""
        if "computed" not in self.features:
            self.fail("feature_off", loc, "values computed from two fields are switched off")
            return None
        nested = [side for side in (expr.left, expr.right) if not isinstance(side, str)]
        if nested and "computed3" not in self.features:
            self.fail("feature_off", loc, "values computed from three fields are switched off")
            return None
        if len(nested) > 1:
            self.fail(
                "computed_type",
                loc,
                "a computed value takes at most three fields: only one side may be computed",
            )
            return None
        parts: list[tuple[ResolvedField, FieldDef]] = []
        for side, ref in (("left", expr.left), ("right", expr.right)):
            if not isinstance(ref, str):
                inner = self._computed(ref, f"{loc}.{side}")
                if inner is None:
                    return None
                parts.append(inner)
                continue
            resolved = self.resolve(ref, f"{loc}.{side}")
            if resolved is None:
                return None
            if resolved[0].type not in NUMERIC_TYPES:
                self.fail("computed_type", f"{loc}.{side}", f"{ref} is {resolved[0].type}")
                return None
            parts.append(resolved)
        (left, ldef), (right, rdef) = parts
        # An inner part's alias is never a column, so it never names one.
        alias = expr.alias if isinstance(expr, Computed) else None
        label = alias or f"{left.name}_{_OP_WORDS[expr.op]}_{right.name}"
        return self._expression(expr.op, label, (left, right), None, (ldef, rdef))

    def _duration(self, expr: DaysBetween, loc: str) -> tuple[ResolvedField, FieldDef] | None:
        if "durations" not in self.features:
            self.fail("feature_off", loc, "durations are switched off")
            return None
        if len(expr.days_between) != 2 or expr.days_between[0] == NOW:
            self.fail("value_shape", loc, "days_between takes [start field, end field or now]")
            return None
        parts: list[tuple[ResolvedField, FieldDef]] = []
        for index, ref in enumerate(expr.days_between):
            if ref == NOW:
                continue
            resolved = self.resolve(ref, f"{loc}.days_between[{index}]")
            if resolved is None:
                return None
            if resolved[0].type not in TEMPORAL_TYPES:
                self.fail(
                    "duration_type",
                    f"{loc}.days_between[{index}]",
                    f"{ref} is {resolved[0].type}, not a date",
                )
                return None
            parts.append(resolved)
        to_now = expr.days_between[1] == NOW
        end = NOW if to_now else parts[1][0].name
        label = expr.alias or f"days_{parts[0][0].name}_to_{end}"
        return self._expression(
            "days_between",
            label,
            tuple(p for p, _ in parts),
            naive_utc(self.now) if to_now else None,
            tuple(d for _, d in parts),
        )

    def _expression(
        self,
        op: str,
        label: str,
        parts: tuple[ResolvedField, ...],
        now: datetime | None,
        defs: tuple[FieldDef, ...],
    ) -> tuple[ResolvedField, FieldDef]:
        rfield = ResolvedField(
            alias=parts[0].alias,
            entity=self.base,
            name=label,
            column="",
            type="number",
            is_base=True,
            expr=op,
            parts=parts,
            now=now,
        )
        fdef = FieldDef(
            column=label,
            type="number",
            filterable=all(d.filterable for d in defs),
            # A count of days is a measure whatever its dates allow; a product or a
            # difference is one when both of its fields are.
            aggregatable=op == "days_between" or all(d.aggregatable for d in defs),
        )
        return rfield, fdef

    def convert(self, value: Scalar | None, ftype: FieldType, location: str) -> Value | None:
        ok = True
        out: Value | None = None
        if ftype == "integer":
            ok = isinstance(value, int) and not isinstance(value, bool)
            out = value
        elif ftype == "number":
            ok = isinstance(value, int | float) and not isinstance(value, bool)
            out = value
        elif ftype == "text":
            ok = isinstance(value, str)
            out = value
        elif ftype == "boolean":
            ok = isinstance(value, bool)
            out = value
        elif ftype == "date":
            try:
                out = date.fromisoformat(value) if isinstance(value, str) else None
            except ValueError:
                out = None
            ok = out is not None
        else:
            try:
                out = naive_utc(datetime.fromisoformat(value)) if isinstance(value, str) else None
            except ValueError:
                out = None
            ok = out is not None
        if not ok:
            self.fail("value_type", location, f"{value!r} is not a valid {ftype}")
            return None
        return out

    def categorical(self, value: Value, fdef: FieldDef, location: str) -> Value | None:
        """An exact allowed value wins. Otherwise a case-insensitive match is used only if
        exactly one value (or alias target) matches; two that differ only by case are
        ambiguous, never silently swapped."""
        if not (fdef.categorical and fdef.allowed_values and isinstance(value, str)):
            return value
        if value in fdef.allowed_values:
            return value
        lowered = value.lower()
        matches = {allowed for allowed in fdef.allowed_values if allowed.lower() == lowered}
        if not matches:
            matches = {t for alias, t in fdef.value_aliases.items() if alias.lower() == lowered}
        if len(matches) == 1:
            return matches.pop()
        if len(matches) > 1:
            self.fail(
                "ambiguous_value",
                location,
                f"{value!r} matches {sorted(matches)} in {fdef.column}; use the exact value",
            )
            return None
        self.fail(
            "value_not_allowed",
            location,
            f"{value!r} is not one of {fdef.column}'s allowed values",
        )
        return None

    def check_shape(self) -> bool:
        intent = self.intent
        loc = "intent_type"
        if intent.per is not None:
            if "two_step" not in self.features:
                self.fail("feature_off", "per", "two-step summaries are switched off")
                return False
            if intent.intent_type == "grouped_summary" and "per_group" in self.features:
                if intent.rank_within is not None:
                    self.fail("per_misuse", "per", "grouped per takes no rank_within")
                    return False
            elif (
                intent.intent_type != "summary"
                or intent.group_by
                or intent.having
                or intent.order_by
                or intent.limit is not None
            ):
                self.fail(
                    "per_misuse",
                    "per",
                    "per needs a summary without outer grouping, having, order or limit",
                )
                return False
        if intent.intent_type == "unanswerable":
            populated = (
                intent.select
                or intent.metrics
                or intent.filters
                or intent.having
                or intent.group_by
                or intent.date_range
                or intent.order_by
                or intent.limit is not None
                or intent.grain
                or intent.series
                or intent.rank_within is not None
            )
            if intent.unanswerable_reason is None:
                self.fail("intent_shape", loc, "unanswerable needs an unanswerable_reason")
            elif _is_placeholder(intent.unanswerable_reason):
                self.fail(
                    "placeholder_reason",
                    "unanswerable_reason",
                    "say what the question needs that the data does not have",
                )
            if populated:
                self.fail("intent_shape", loc, "unanswerable takes no query fields")
            return False
        if intent.unanswerable_reason is not None:
            if _is_placeholder(intent.unanswerable_reason):
                # Models fill the field with "none" on ordinary questions; telling them to
                # drop it lets the retry succeed.
                self.fail(
                    "placeholder_reason",
                    "unanswerable_reason",
                    "leave unanswerable_reason out unless the intent is unanswerable",
                )
            else:
                self.fail("intent_shape", loc, "only unanswerable takes an unanswerable_reason")
        if intent.entity is None:
            self.fail("intent_shape", "entity", f"{intent.intent_type} needs an entity")
        if intent.intent_type == "date_series":
            self.check_series_shape()
            if intent.rank_within is not None and self._rank_allowed():
                self.fail("rank_misuse", "rank_within", "date_series takes no rank_within")
            return intent.entity is not None
        if intent.grain is not None or intent.series:
            self.fail("series_shape", loc, "only date_series takes grain and series")
        if intent.date_range is not None and intent.date_range.field is None:
            self.fail("invalid_date_range", "date_range", "date_range needs a field")
        if intent.intent_type == "row_list":
            if not intent.select:
                self.fail("intent_shape", loc, "row_list needs select")
            if intent.metrics or intent.group_by or intent.having:
                self.fail("intent_shape", loc, "row_list takes no metrics, group_by or having")
        else:
            if not intent.metrics:
                self.fail("intent_shape", loc, f"{intent.intent_type} needs metrics")
            if intent.select:
                self.fail("intent_shape", loc, f"{intent.intent_type} takes no select")
            if intent.intent_type == "summary" and intent.group_by:
                self.fail("intent_shape", loc, "summary takes no group_by; use grouped_summary")
            if intent.intent_type == "grouped_summary" and not intent.group_by:
                self.fail("intent_shape", loc, "grouped_summary needs group_by")
        if intent.having and not intent.group_by:
            self.fail("having_without_group_by", "having", "having needs a group_by")
        return intent.entity is not None

    def check_series_shape(self) -> None:
        intent = self.intent
        loc = "intent_type"
        if intent.grain is None:
            self.fail("series_shape", "grain", "date_series needs a grain")
        if not 1 <= len(intent.series) <= MAX_SERIES:
            self.fail("series_shape", "series", f"date_series takes 1 to {MAX_SERIES} series")
        if intent.metrics or intent.select or intent.group_by or intent.having:
            self.fail(
                "series_shape",
                loc,
                "date_series takes no metrics, select, group_by or having; put each "
                "metric in a series",
            )
        if intent.order_by or intent.limit is not None:
            self.fail("series_shape", loc, "date_series is always ordered by period, uncapped")
        if intent.date_range is not None and intent.date_range.field is not None:
            self.fail(
                "series_shape",
                "date_range.field",
                "leave date_range.field out: each series uses its own date_field",
            )
        for index, series in enumerate(intent.series):
            metric = series.metric
            if (
                metric.agg in ("ratio", "calc", "share")
                or metric.where
                or metric.alias is not None
                or metric.numerator is not None
                or metric.denominator is not None
                or metric.as_percent
                or metric.related is not None
                or metric.op is not None
                or metric.left is not None
                or metric.right is not None
                or metric.of is not None
                or metric.within is not None
            ):
                self.fail(
                    "series_shape",
                    f"series[{index}].metric",
                    "a series metric is a plain aggregate; put where and alias on the series",
                )
            if series.alias is None:
                self.fail("series_shape", f"series[{index}].alias", "each series needs an alias")

    def check_condition(self, cond: Condition, loc: str, top: bool = False) -> Predicate | None:
        """`top`: a filter of the intent itself, the only place an aggregate value may be."""
        resolved = self.resolve_expr(cond.field, f"{loc}.field")
        if resolved is None:
            return None
        rfield, fdef = resolved
        if not fdef.filterable:
            self.fail("not_filterable", f"{loc}.field", f"{cond.field} is not filterable")
            return None
        op = cond.op
        if isinstance(cond.value, AggregateOf):
            return self.check_vs_aggregate(cond, cond.value, rfield, fdef, loc, top)
        if op in _RANGE_OPS and rfield.type not in _ORDERABLE:
            self.fail("operator_type", f"{loc}.op", f"{op} does not apply to {rfield.type}")
            return None
        if op == "ilike_contains" and rfield.type != "text":
            self.fail("operator_type", f"{loc}.op", "ilike_contains needs a text field")
            return None

        if cond.other_field is not None:
            return self.check_comparison(cond, rfield, loc)

        if op == "in":
            if cond.values is None or cond.value is not None:
                self.fail("value_shape", loc, "in takes `values`")
                return None
            if not cond.values:
                self.fail("empty_in", f"{loc}.values", "in needs at least one value")
                return None
            return self._values_predicate(rfield, fdef, op, cond.values, loc)
        if op == "between":
            if cond.values is None or len(cond.values) != 2 or cond.value is not None:
                self.fail("value_shape", loc, "between takes `values: [low, high]`")
                return None
            predicate = self._values_predicate(rfield, fdef, op, cond.values, loc)
            if predicate is None:
                return None
            low, high = predicate.values
            if low > high:  # type: ignore[operator]
                self.fail("reversed_between", f"{loc}.values", f"{low!r} > {high!r}")
                return None
            return predicate
        if op == "is_null":
            if cond.values is not None or not isinstance(cond.value, bool | None):
                self.fail("value_shape", loc, "is_null takes `value: true|false` or nothing")
                return None
            return Predicate(rfield, op, (cond.value is not False,))
        # eq, neq, gt, gte, lt, lte, ilike_contains
        if cond.values is not None or cond.value is None:
            self.fail("value_shape", loc, f"{op} takes one `value`")
            return None
        assert not isinstance(cond.value, AggregateOf)
        if op == "ilike_contains":
            if not isinstance(cond.value, str) or not cond.value:
                self.fail("value_type", f"{loc}.value", "ilike_contains needs non-empty text")
                return None
            return Predicate(rfield, op, (cond.value,))
        return self._values_predicate(rfield, fdef, op, [cond.value], loc)

    def check_vs_aggregate(
        self,
        cond: Condition,
        of: AggregateOf,
        rfield: ResolvedField,
        fdef: FieldDef,
        loc: str,
        top: bool,
    ) -> Predicate | None:
        """The aggregate's rows are filled in by `run`, once every filter is known."""
        if "vs_aggregate" not in self.features:
            self.fail("feature_off", loc, "comparison with an aggregate is switched off")
            return None
        if not top or self.intent.intent_type not in ("summary", "row_list"):
            self.fail(
                "vs_aggregate_scope",
                loc,
                "compare with an aggregate only in a top-level filter of a summary or row_list",
            )
            return None
        if cond.op not in COMPARISON_OPS or cond.values is not None or cond.other_field:
            self.fail("value_shape", loc, f"{{of: {of.of}}} works with eq..lte")
            return None
        if rfield.expr is not None or not rfield.is_base or rfield.type not in NUMERIC_TYPES:
            self.fail(
                "vs_aggregate_scope",
                f"{loc}.field",
                "compare with an aggregate only on a numeric field of the base entity",
            )
            return None
        if not fdef.aggregatable:
            self.fail("not_aggregatable", f"{loc}.field", f"{cond.field} is not aggregatable")
            return None
        return Predicate(rfield, cond.op, (), of=of.of)

    def _with_scopes(self, where: list[WhereItem]) -> list[WhereItem]:
        """Each aggregate comparison's rows: every other filter and the date range, which
        must all read the base entity alone (no join, no related rows)."""
        compared = [w for w in where if isinstance(w, Predicate) and w.of is not None]
        if not compared:
            return where
        scope: list[Predicate | PredicateGroup] = []
        for item in where:
            if isinstance(item, Predicate) and item.of is not None:
                continue
            if isinstance(item, PlanExists) or any(
                leaf.alias != self.base_alias
                for p in _flatten([item])
                for f in (p.field, p.other)
                if f is not None
                for leaf in _leaves(f)
            ):
                self.fail(
                    "vs_aggregate_scope",
                    "filters",
                    "an aggregate comparison needs every other filter on the base entity",
                )
                return where
            scope.append(item)
        return [
            Predicate(w.field, w.op, w.values, w.other, w.of, tuple(scope))
            if isinstance(w, Predicate) and w.of is not None
            else w
            for w in where
        ]

    def check_has(self, item: HasFilter, loc: str) -> PlanExists | None:
        if "has" not in self.features:
            self.fail("feature_off", loc, "has / has none filters are switched off")
            return None
        found = self._related_rows(item.has, item.where, item.none, loc, f"{loc}.has")
        return None if found is None else found[0]

    def _related_rows(
        self,
        has: str,
        where: list[Condition],
        none: bool,
        loc: str,
        has_loc: str,
        field: FieldExpr | None = None,
    ) -> tuple[PlanExists, tuple[ResolvedField, FieldDef] | None] | None:
        """`has` names an entity whose rows each lead to one base row: directly, by a
        link (`entity@link` picks one of two), or along one shortest chain of
        many-to-one links (work orders -> sites -> customers). `where` and `field` are
        read from that entity, through many-to-one links only."""
        assert self.base_def is not None
        name, _, link = has.partition("@")
        if link and "link_roles" not in self.features:
            self.fail("feature_off", has_loc, "named links are switched off")
            return None
        child = self._find_entity(name)
        if child is None:
            self.fail("unknown_entity", has_loc, f"no entity {name!r}")
            return None
        sub = _Validator(
            self.intent, self.registry, self.now, self.row_cap, self.features, f"h{len(self.subs)}_"
        )
        self.subs.append(sub)
        sub.aggregated = False
        sub.base = child
        sub.base_def = self.registry.entities[child]
        sub.paths = _shortest_paths(self.registry, child)
        direct = [
            rel
            for rel in self.registry.relationships
            if rel.from_entity == child and rel.to_entity == self.base and child != self.base
        ]
        if link:
            # As in `_linked_path`: a hidden link is never one the model can name.
            direct = [
                rel
                for rel in direct
                if rel.from_field == link.lower() and link_shown(self.registry, rel)
            ]
        if len(direct) > 1:
            message = f"{child} points at {self.base} more than one way"
            shown = [rel for rel in direct if link_shown(self.registry, rel)]
            if "link_roles" in self.features and shown:
                forms = ", ".join(f"{child}@{rel.from_field}" for rel in shown)
                message += f"; name the link: {forms}"
            self.fail("ambiguous_path", has_loc, message)
            return None
        if direct:
            link_alias = sub.base_alias
            column = sub.base_def.fields[direct[0].from_field].column
            parent_column = self.base_def.fields[direct[0].to_field].column
        else:
            info = sub.paths.get(self.base)
            if link or child == self.base or info is None or any(e.down for e in info.path):
                self.fail("has_link", has_loc, f"rows of {child} do not lead to {self.base}")
                return None
            if info.count > 1:
                self.fail(
                    "ambiguous_path",
                    has_loc,
                    f"{child} leads to {self.base} more than one way",
                )
                return None
            if len(self.base_def.primary_key) != 1:
                self.fail("has_link", has_loc, f"{self.base} has no single-column key")
                return None
            link_alias = sub._alias_for(info.path)
            column = parent_column = self.base_def.fields[self.base_def.primary_key[0]].column
        predicates = [
            sub.check_condition(cond, f"{loc}.where[{index}]") for index, cond in enumerate(where)
        ]
        resolved = None if field is None else sub.resolve_expr(field, f"{loc}.field")
        self.issues += sub.issues
        if sub.issues:
            return None
        exists = PlanExists(
            none=none,
            table=sub.base_def.table,
            db_schema=sub.base_def.db_schema,
            alias=sub.base_alias,
            link_alias=link_alias,
            column=column,
            parent_column=parent_column,
            joins=tuple(sub.joins),
            where=tuple(p for p in predicates if p is not None),
        )
        return exists, resolved

    def _values_predicate(
        self, rfield: ResolvedField, fdef: FieldDef, op: str, raw: list[Scalar], loc: str
    ) -> Predicate | None:
        values: list[Value] = []
        for index, item in enumerate(raw):
            converted = self.convert(item, rfield.type, f"{loc}.values[{index}]")
            if converted is None:
                return None
            if op in ("eq", "neq", "in"):
                converted = self.categorical(converted, fdef, f"{loc}.values[{index}]")
                if converted is None:
                    return None
            values.append(converted)
        return Predicate(rfield, op, tuple(values))

    def check_comparison(
        self, cond: Condition, rfield: ResolvedField, loc: str
    ) -> Predicate | None:
        assert cond.other_field is not None
        if cond.op not in COMPARISON_OPS or cond.value is not None or cond.values is not None:
            self.fail("value_shape", loc, "other_field works with eq..lte and no value")
            return None
        resolved = self.resolve(cond.other_field, f"{loc}.other_field")
        if resolved is None:
            return None
        other, other_def = resolved
        if not other_def.filterable:
            self.fail("not_filterable", f"{loc}.other_field", f"{cond.other_field} not filterable")
            return None
        if _family(rfield.type) != _family(other.type):
            self.fail(
                "column_comparison_type",
                loc,
                f"cannot compare {rfield.type} with {other.type}",
            )
            return None
        return Predicate(rfield, cond.op, (), other)

    def check_filters(self) -> list[WhereItem]:
        out: list[WhereItem] = []
        for index, item in enumerate(self.intent.filters):
            loc = f"filters[{index}]"
            if isinstance(item, Condition):
                predicate = self.check_condition(item, loc, top=True)
                if predicate is not None:
                    out.append(predicate)
                continue
            if isinstance(item, HasFilter):
                exists = self.check_has(item, loc)
                if exists is not None:
                    out.append(exists)
                continue
            out_group = self.check_group(item, loc)
            if out_group is not None:
                out.append(out_group)
        return out

    def check_group(self, group: FilterGroup, loc: str) -> PredicateGroup | None:
        if (group.any_of is None) == (group.all_of is None):
            self.fail("value_shape", loc, "a filter group has exactly one of any_of / all_of")
            return None
        mode: Literal["any_of", "all_of"] = "any_of" if group.any_of is not None else "all_of"
        conditions = group.any_of if group.any_of is not None else group.all_of
        assert conditions is not None
        if not conditions:
            self.fail("value_shape", loc, f"{mode} needs at least one condition")
            return None
        predicates: list[Predicate] = []
        for index, cond in enumerate(conditions):
            predicate = self.check_condition(cond, f"{loc}.{mode}[{index}]")
            if predicate is not None:
                predicates.append(predicate)
        if len(predicates) != len(conditions):
            return None
        return PredicateGroup(mode, tuple(predicates))

    def check_date_range(self, where: Sequence[WhereItem]) -> list[Predicate]:
        dr = self.intent.date_range
        if dr is None or dr.field is None:
            return []
        loc = "date_range"
        resolved = self.resolve(dr.field, f"{loc}.field")
        if resolved is None:
            return []
        rfield, fdef = resolved
        if rfield.type not in TEMPORAL_TYPES:
            self.fail("date_range_field_type", loc, f"{dr.field} is {rfield.type}, not a date")
            return []
        if not self.period_field_ok(rfield, fdef, dr.field, where, loc):
            return []
        period = self.resolve_period()
        if period is None:
            return []
        return _period_predicates(rfield, period)

    def resolve_period(self) -> tuple[datetime, datetime] | None:
        dr = self.intent.date_range
        assert dr is not None
        loc = "date_range"
        absolute = dr.start is not None or dr.end is not None
        if (dr.relative is None) == (not absolute):
            self.fail("invalid_date_range", loc, "give either relative or start+end")
            return None
        if dr.relative is not None:
            try:
                return resolve_relative(dr.relative, dr.n, self.now)
            except ValueError as exc:
                self.fail("invalid_date_range", loc, str(exc))
                return None
        if dr.n is not None or dr.start is None or dr.end is None:
            self.fail("invalid_date_range", loc, "absolute ranges need start and end")
            return None
        try:
            start = naive_utc(datetime.fromisoformat(dr.start))
            end = naive_utc(datetime.fromisoformat(dr.end))
        except ValueError:
            self.fail("invalid_date_range", loc, "start/end must be ISO dates")
            return None
        if start >= end:
            self.fail("reversed_between", loc, f"start {dr.start} is not before end {dr.end}")
            return None
        return start, end

    def period_field_ok(
        self,
        rfield: ResolvedField,
        fdef: FieldDef,
        ref: str,
        where: Sequence[WhereItem],
        loc: str,
    ) -> bool:
        if not fdef.filterable:
            self.fail("not_filterable", f"{loc}.field", f"{ref} is not filterable")
            return False
        if rfield.key in {p.field.key for p in _flatten(where)}:
            self.fail(
                "date_range_duplicate",
                loc,
                f"{ref} is filtered twice; use date_range or a filter, not both",
            )
            return False
        return True

    def metric_field(self, metric: Metric, loc: str) -> tuple[bool, ResolvedField | None]:
        """Checks a plain metric's field. Returns (ok, the resolved field or None for a
        count of rows)."""
        if metric.agg == "median" and not self.check_median(metric, loc):
            return False, None
        if metric.field is None and metric.distinct:
            # Rows have no value to be distinct on: a conditional count would collapse
            # to 0 or 1.
            self.fail("value_shape", loc, "distinct needs a field to count distinct values of")
            return False, None
        if metric.field is None:
            if metric.agg != "count":
                self.fail("value_shape", loc, f"{metric.agg} needs a field")
                return False, None
            return True, None
        resolved = self.resolve_expr(metric.field, f"{loc}.field")
        if resolved is None:
            return False, None
        rfield, fdef = resolved
        if (
            metric.agg in ("sum", "avg", "median", "percentile")
            and rfield.type not in NUMERIC_TYPES
        ):
            self.fail("aggregate_type", loc, f"{metric.agg} needs a numeric field")
            return False, None
        if metric.agg in ("min", "max") and rfield.type not in _ORDERABLE:
            self.fail("aggregate_type", loc, f"{metric.agg} needs a number or date")
            return False, None
        if metric.agg not in ("count", "count_distinct") and not fdef.aggregatable:
            self.fail("not_aggregatable", loc, f"{metric.field} is not aggregatable")
            return False, None
        return True, rfield

    def check_percentile(self, metric: Metric, loc: str) -> bool:
        if metric.agg != "percentile":
            if metric.percentile is not None:
                self.fail("percentile_misuse", loc, "percentile belongs to agg percentile")
                return False
            return True
        if "grouped_stats" not in self.features:
            self.fail("feature_off", loc, "percentiles are switched off")
            return False
        if loc.startswith("per.metrics"):
            self.fail("percentile_misuse", loc, "percentile cannot be used inside per")
            return False
        if (
            metric.percentile is None
            or metric.distinct
            or metric.where
            or metric.related is not None
            or metric.op is not None
            or metric.left is not None
            or metric.right is not None
            or metric.of is not None
            or metric.within is not None
            or metric.numerator is not None
            or metric.denominator is not None
            or metric.as_percent
        ):
            self.fail(
                "percentile_misuse", loc, "a percentile takes percentile, field and alias only"
            )
            return False
        return True

    def check_median(self, metric: Metric, loc: str) -> bool:
        if "median" not in self.features:
            self.fail("feature_off", loc, "median is switched off")
            return False
        if "grouped_stats" not in self.features and (
            self.intent.intent_type != "summary" or self.intent.group_by
        ):
            self.fail("median_misuse", loc, "median is only available as an ungrouped summary")
            return False
        if metric.distinct or metric.where:
            self.fail("median_misuse", loc, "median takes no distinct or metric-level where")
            return False
        return True

    def check_series(self, where: Sequence[WhereItem]) -> list[PlanSeries]:
        """Each series is checked on its own: its metric, its date field (fan-out
        included) and its conditions. The period, when given, is resolved once and
        applied to each series by its own date field."""
        dr = self.intent.date_range
        period = self.resolve_period() if dr is not None else None
        out: list[PlanSeries] = []
        labels: set[str] = set()
        for index, series in enumerate(self.intent.series):
            loc = f"series[{index}]"
            metric = series.metric
            if (
                metric.agg in ("ratio", "calc", "share")
                or metric.related is not None
                or metric.op is not None
                or metric.left is not None
                or metric.right is not None
                or metric.of is not None
                or metric.within is not None
                or series.alias is None
            ):
                continue  # series_shape already says why
            if not self.check_percentile(metric, f"{loc}.metric"):
                continue
            ok, rfield = self.metric_field(metric, f"{loc}.metric")
            resolved = self.resolve(series.date_field, f"{loc}.date_field")
            conditions = [
                self.check_condition(cond, f"{loc}.where[{i}]")
                for i, cond in enumerate(series.where)
            ]
            own = [c for c in conditions if c is not None]
            label = series.alias
            if not _ALIAS.match(label):
                self.fail("invalid_alias", f"{loc}.alias", f"{label!r} is not a slug")
                ok = False
            elif label == PERIOD_LABEL:
                self.fail("alias_collision", f"{loc}.alias", f"{label!r} is the period column")
                ok = False
            elif label in labels:
                self.fail("duplicate_alias", f"{loc}.alias", f"{label!r} is used twice")
                ok = False
            labels.add(label)
            if resolved is None or len(own) != len(conditions) or not ok:
                continue
            date_field, fdef = resolved
            if date_field.type not in TEMPORAL_TYPES:
                self.fail(
                    "series_date_field",
                    f"{loc}.date_field",
                    f"{series.date_field} is {date_field.type}, not a date",
                )
                continue
            if period is not None:
                if not self.period_field_ok(
                    date_field, fdef, series.date_field, [*where, *own], f"{loc}.date_field"
                ):
                    continue
                own += _period_predicates(date_field, period)
            distinct = metric.distinct or metric.agg == "count_distinct"
            plan_metric = PlanMetric(
                label, metric.agg, rfield, distinct, percentile=metric.percentile
            )
            out.append(PlanSeries(label, plan_metric, date_field, tuple(own)))
        return out

    def check_metrics(
        self,
        metrics: Sequence[Metric],
        group_labels: set[str],
        location: str = "metrics",
        per: PlanPer | None = None,
    ) -> list[PlanMetric]:
        """Metric labels must be unique and must not reuse a group_by label: a metric
        labelled like a group would shadow it in HAVING and ORDER BY."""
        out: list[PlanMetric] = []
        labels: set[str] = set()
        for index, metric in enumerate(metrics):
            loc = f"{location}[{index}]"
            rfield: ResolvedField | None = None
            per_field: str | None = None
            related: PlanRelated | None = None
            calc = metric.op is not None or metric.left is not None or metric.right is not None
            share = metric.agg == "share" or metric.of is not None or metric.within is not None
            if not self.check_percentile(metric, loc):
                continue
            if per is not None:
                if not self.check_outer_metric(metric, loc, per):
                    continue
                if isinstance(metric.field, str):
                    per_field = metric.field
            elif metric.agg == "median" and location == "per.metrics":
                self.fail("median_misuse", loc, "median cannot be used inside per")
                continue
            elif metric.agg == "calc" or calc:
                if not self.check_calc_shape(metric, loc):
                    continue
            elif share:
                if not self.check_share_shape(metric, loc, location):
                    continue
            elif metric.related is not None:
                related = self.check_related(metric, loc, location)
                if related is None:
                    continue
            elif metric.agg == "ratio":
                if (
                    metric.field is not None
                    or metric.distinct
                    or metric.where
                    or metric.numerator is None
                    or metric.denominator is None
                ):
                    self.fail(
                        "ratio_shape",
                        loc,
                        "a ratio takes numerator, denominator and as_percent only",
                    )
                    continue
            elif (
                metric.numerator is not None or metric.denominator is not None or metric.as_percent
            ):
                self.fail(
                    "ratio_shape",
                    loc,
                    "numerator, denominator and as_percent belong to agg ratio",
                )
                continue
            else:
                ok, rfield = self.metric_field(metric, loc)
                if not ok:
                    continue
            # A keep-zero total's `where` reads the related rows; it was checked there.
            conditions = [
                self.check_condition(cond, f"{loc}.where[{i}]")
                for i, cond in enumerate(metric.where if related is None else [])
            ]
            where = [c for c in conditions if c is not None]
            if len(where) != len(conditions):
                continue
            if metric.alias is not None:
                if not _ALIAS.match(metric.alias):
                    self.fail("invalid_alias", f"{loc}.alias", f"{metric.alias!r} is not a slug")
                    continue
                label = metric.alias
                if label in group_labels:
                    self.fail(
                        "alias_collision",
                        f"{loc}.alias",
                        f"{label!r} is already a group_by label",
                    )
                    continue
            else:
                name = rfield.name if rfield is not None else per_field
                if share:
                    name = metric.of
                label = metric.agg if name is None else f"{metric.agg}_{name}"
                suffix = 2
                base_label = label
                while label in labels or label in group_labels:
                    label = f"{base_label}_{suffix}"
                    suffix += 1
            if label in labels:
                self.fail("duplicate_alias", f"{loc}.alias", f"{label!r} is used twice")
                continue
            labels.add(label)
            distinct = metric.distinct or metric.agg == "count_distinct"
            out.append(
                PlanMetric(
                    label,
                    metric.agg,
                    rfield,
                    distinct,
                    tuple(where),
                    metric.numerator,
                    metric.denominator,
                    metric.as_percent,
                    per_field,
                    related,
                    metric.op,
                    metric.left,
                    metric.right,
                    metric.of,
                    tuple(metric.within or ()),
                    metric.percentile,
                )
            )
        return self._check_ratio_refs(out, location)

    def check_calc_shape(self, metric: Metric, loc: str) -> bool:
        if metric.agg != "calc":
            self.fail("calc_shape", loc, "op, left and right belong to agg calc")
            return False
        if "metric_math" not in self.features:
            self.fail("feature_off", loc, "arithmetic on metrics is switched off")
            return False
        if (
            metric.field is not None
            or metric.distinct
            or metric.where
            or metric.numerator is not None
            or metric.denominator is not None
            or metric.as_percent
            or metric.related is not None
            or metric.op is None
            or metric.left is None
            or metric.right is None
            or metric.of is not None
            or metric.within is not None
        ):
            self.fail("calc_shape", loc, "a calc takes op, left, right and alias only")
            return False
        return True

    def check_share_shape(self, metric: Metric, loc: str, location: str) -> bool:
        """The form of a share; what it divides and within which groups are checked once
        every metric and group is known (`_check_shares`)."""
        if metric.agg != "share":
            self.fail("share_misuse", loc, "of and within belong to agg share")
            return False
        if "share" not in self.features:
            self.fail("feature_off", loc, "shares of a group's total are switched off")
            return False
        if location != "metrics" or self.intent.intent_type != "grouped_summary":
            self.fail("share_misuse", loc, "a share is a metric of a grouped_summary, not per")
            return False
        if (
            metric.field is not None
            or metric.distinct
            or metric.where
            or metric.numerator is not None
            or metric.denominator is not None
            or metric.related is not None
            or metric.of is None
            or metric.within is None
        ):
            self.fail(
                "share_misuse",
                loc,
                "a share takes of, within (empty for all rows), as_percent and alias only",
            )
            return False
        return True

    def _check_shares(self, metrics: list[PlanMetric], groups: list[PlanGroup]) -> list[PlanMetric]:
        """A share divides a count or sum of the same groups by its total over coarser
        groups: `within` names some of the group_by fields, never all of them (each share
        would be 1). Its `within` becomes those groups' labels."""
        by_label = {m.label: m for m in metrics}
        out: list[PlanMetric] = []
        for metric in metrics:
            if metric.agg != "share":
                out.append(metric)
                continue
            loc = f"metrics.{metric.label}"
            part = by_label.get(metric.of or "")
            if part is None or part.agg not in ("count", "sum") or part.distinct:
                self.fail(
                    "share_misuse",
                    f"{loc}.of",
                    f"{metric.of!r} is not a count or sum metric of this intent; a share "
                    "divides a count or a sum (not distinct) by its total",
                )
                continue
            within = self._group_labels_of(metric.within, groups, f"{loc}.within", "share_misuse")
            if within is None:
                continue
            if len(within) == len(groups):
                self.fail(
                    "share_misuse",
                    f"{loc}.within",
                    "within must leave out at least one group_by field, or every share is 1",
                )
                continue
            out.append(replace(metric, within=within))
        return out

    def _group_labels_of(
        self,
        targets: Sequence[str],
        groups: list[PlanGroup],
        loc: str,
        code: ErrorCode,
    ) -> tuple[str, ...] | None:
        """The labels of the group_by fields `targets` names (by label or reference). A
        name grouped beside its entity's key, which is then a group of its own, brings
        that key's group along: a window over the name alone would merge two things
        that share it."""
        labels: list[str] = []
        for index, target in enumerate(targets):
            match = [g for g in groups if target in (g.label, _ref(g.field))]
            if not match:
                self.fail(code, f"{loc}[{index}]", f"{target!r} is not a group_by field")
                return None
            if match[0].label in labels:
                self.fail(code, f"{loc}[{index}]", f"{target!r} is named twice")
                return None
            labels.append(match[0].label)
        for group in [g for g in groups if g.label in labels]:
            if group.key is not None or group.grain is not None:
                continue
            key = self._label_key(group.field)
            if key is None:
                continue
            for other in groups:
                if other.grain is None and other.field.key == key.key and other.label not in labels:
                    labels.append(other.label)
        return tuple(labels)

    def _rank_allowed(self) -> bool:
        if "rank_within" not in self.features:
            self.fail("feature_off", "rank_within", "top rows within each group are switched off")
            return False
        return True

    def check_rank(
        self,
        rank: RankWithin,
        metrics: list[PlanMetric],
        groups: list[PlanGroup],
        select: list[ResolvedField],
    ) -> PlanRank | None:
        """The first `limit` rows of each group. Groups are ranked before `having` would
        filter them, so the two together are refused rather than given one order."""
        if not self._rank_allowed():
            return None
        loc = "rank_within"
        kind = self.intent.intent_type
        if kind not in ("grouped_summary", "row_list"):
            self.fail("rank_misuse", loc, "rank_within needs a grouped_summary or a row_list")
            return None
        if self.intent.having:
            self.fail(
                "rank_misuse",
                loc,
                "rank_within and having cannot be combined: it is unclear which comes first",
            )
            return None
        if not 0 < rank.limit <= self.row_cap:
            self.fail("limit_out_of_range", f"{loc}.limit", f"limit must be 1..{self.row_cap}")
            return None
        if kind == "grouped_summary":
            within = self._group_labels_of(rank.within, groups, f"{loc}.within", "rank_misuse")
            if within is None:
                return None
            if len(within) == len(groups):
                self.fail(
                    "rank_misuse",
                    f"{loc}.within",
                    "within must leave out at least one group_by field, the one ranked",
                )
                return None
            order = self._rank_group_order(rank, metrics, groups, within)
            if order is None:
                return None
            return PlanRank(within, (), order, rank.limit)
        fields = self._rank_fields(rank)
        if fields is None:
            return None
        order = self._rank_row_order(rank, select)
        if order is None:
            return None
        return PlanRank((), fields, order, rank.limit)

    def _rank_group_order(
        self,
        rank: RankWithin,
        metrics: list[PlanMetric],
        groups: list[PlanGroup],
        within: tuple[str, ...],
    ) -> tuple[PlanOrder, ...] | None:
        """A grouped ranking orders by a metric or by a group that is not one of `within`
        (it would be the same value for the whole group). Not by a share: a share is a
        window column of the same step as the ranking's own window, so the ranking cannot
        read it."""
        out: list[PlanOrder] = []
        by_label = {m.label: m for m in metrics}
        for index, order in enumerate(rank.order_by):
            loc = f"rank_within.order_by[{index}]"
            metric = by_label.get(order.target)
            if metric is not None:
                if metric.agg == "share":
                    self.fail("rank_misuse", loc, f"rank by {metric.of!r}, the metric it shares")
                    return None
                out.append(PlanOrder(order.target, None, order.direction))
                continue
            match = [g for g in groups if order.target in (g.label, _ref(g.field))]
            if not match or match[0].label in within:
                self.fail(
                    "invalid_order_by",
                    loc,
                    f"{order.target!r} is neither a metric alias nor a group_by field "
                    "outside within",
                )
                return None
            out.append(PlanOrder(match[0].label, None, order.direction))
        return tuple(out)

    def _rank_fields(self, rank: RankWithin) -> tuple[ResolvedField, ...] | None:
        """A row list's groups: each field's value, and its entity's key beside a label."""
        out: list[ResolvedField] = []
        for index, ref in enumerate(rank.within):
            loc = f"rank_within.within[{index}]"
            resolved = self.resolve(ref, loc)
            if resolved is None:
                return None
            rfield = resolved[0]
            if any(f.key == rfield.key for f in out):
                self.fail("rank_misuse", loc, f"{ref!r} is named twice")
                return None
            key = self._label_key(rfield)
            if key is not None and all(f.key != key.key for f in out):
                out.append(key)
            out.append(rfield)
        return tuple(out)

    def _rank_row_order(
        self, rank: RankWithin, select: list[ResolvedField]
    ) -> tuple[PlanOrder, ...] | None:
        computed = {f.label: f for f in select if f.expr is not None}
        out: list[PlanOrder] = []
        for index, order in enumerate(rank.order_by):
            if order.target in computed:
                out.append(PlanOrder(None, computed[order.target], order.direction))
                continue
            resolved = self.resolve(order.target, f"rank_within.order_by[{index}].target")
            if resolved is None:
                return None
            out.append(PlanOrder(None, resolved[0], order.direction))
        return tuple(out)

    def check_related(self, metric: Metric, loc: str, location: str) -> PlanRelated | None:
        """A count or sum of the related rows of each base row. The related rows are
        totalled per base row before they meet the base query, so the base rows never
        multiply."""
        assert metric.related is not None
        if "keep_zero" not in self.features:
            self.fail("feature_off", loc, "related totals are switched off")
            return None
        if location != "metrics" or self.intent.intent_type not in ("summary", "grouped_summary"):
            self.fail(
                "related_misuse",
                loc,
                "a related total is a metric of a summary or grouped_summary, not inside per",
            )
            return None
        if (
            metric.agg not in _RELATED_AGGS
            or metric.distinct
            or metric.numerator is not None
            or metric.denominator is not None
            or metric.as_percent
        ):
            self.fail("related_misuse", loc, "a related total is a count or a sum, not distinct")
            return None
        if metric.agg == "sum" and metric.field is None:
            self.fail("value_shape", loc, "sum needs a field")
            return None
        found = self._related_rows(
            metric.related, metric.where, False, loc, f"{loc}.related", metric.field
        )
        if found is None:
            return None
        rows, resolved = found
        if resolved is None:
            return PlanRelated(rows, None)
        rfield, fdef = resolved
        if metric.agg == "sum" and rfield.type not in NUMERIC_TYPES:
            self.fail("aggregate_type", loc, "sum needs a numeric field")
            return None
        if metric.agg == "sum" and not fdef.aggregatable:
            self.fail("not_aggregatable", loc, f"{metric.field} is not aggregatable")
            return None
        return PlanRelated(rows, rfield)

    def check_outer_metric(self, metric: Metric, loc: str, per: PlanPer) -> bool:
        if metric.agg == "median" and not self.check_median(metric, loc):
            return False
        if (
            metric.distinct
            or metric.where
            or metric.numerator is not None
            or metric.denominator is not None
            or metric.as_percent
            or metric.related is not None
            or metric.op is not None
            or metric.left is not None
            or metric.right is not None
            or metric.of is not None
            or metric.within is not None
        ):
            self.fail("per_misuse", loc, "outer metrics take only agg, field and alias")
            return False
        if metric.agg == "count" and metric.field is None:
            return True
        if metric.agg not in {"sum", "avg", "min", "max", "median", "percentile"} or not isinstance(
            metric.field, str
        ):
            self.fail("per_misuse", loc, "count groups or summarize a numeric per metric alias")
            return False
        inner = next((m for m in per.metrics if m.label == metric.field), None)
        if inner is None:
            self.fail("unknown_metric", f"{loc}.field", f"no per metric labelled {metric.field!r}")
            return False
        if _is_temporal(inner):
            self.fail("aggregate_type", loc, "outer metrics need a numeric per metric")
            return False
        return True

    def check_per(self, per: PerStage) -> PlanPer:
        groups = self.check_group_by(per.group_by, "per.group_by")
        metrics = self.check_metrics(per.metrics, _group_labels(groups), "per.metrics")
        having = self.check_having(per.having, metrics, "per.having")
        return PlanPer(tuple(groups), tuple(metrics), tuple(having))

    def check_per_groups(self, per: PlanPer, outer: Sequence[PlanGroup]) -> None:
        """A raw grouping field fixes that value. A complete entity key or the source
        column of a many-to-one link also fixes fields reached along that join path."""
        inner_fields = [
            field
            for group in per.group_by
            if group.grain is None
            for field in (group.field, group.key)
            if field is not None
        ]
        # A converted value can combine distinct stored keys, such as two timestamp
        # spellings of one instant. Only unconverted values prove a raw key fixed.
        raw = {
            (field.alias, field.column)
            for field in inner_fields
            if not field.text_number and field.type != "datetime"
        }
        fixed: set[str] = set()
        for rfield in inner_fields:
            key = self._key_of(rfield.entity, rfield.alias, rfield.is_base, rfield.link)
            if key and all((part.alias, part.column) in raw for part in key):
                fixed.add(rfield.alias)
        for join in self.joins:
            if join.parent_alias in fixed or (join.parent_alias, join.parent_column) in raw:
                fixed.add(join.alias)

        grouped = {(group.field.alias, group.field.name, group.grain) for group in per.group_by}
        for group in outer:
            rfield = group.field
            value_fixed = (
                rfield.alias in fixed
                or (rfield.alias, rfield.column) in raw
                or (rfield.alias, rfield.name, None) in grouped
                or (rfield.alias, rfield.name, group.grain) in grouped
            )
            key_fixed = (
                group.key is None
                or group.key.alias in fixed
                or (group.key.alias, group.key.column) in raw
            )
            if not (value_fixed and key_fixed):
                self.fail(
                    "per_misuse",
                    "group_by",
                    f"{group.label} is not fixed within each per group; it could split the group",
                )

    def _check_ratio_refs(self, metrics: list[PlanMetric], location: str) -> list[PlanMetric]:
        """Both parts must be other, non-ratio metrics of this intent, so a ratio is
        always one level deep and is computed over the same rows as its parts."""
        plain = {m.label: m for m in metrics if m.agg not in ("ratio", "share")}
        out: list[PlanMetric] = []
        for metric in metrics:
            if metric.agg == "ratio":
                parts = (metric.numerator, metric.denominator)
                bad = [r for r in parts if r not in plain]
                if bad:
                    self.fail(
                        "ratio_ref",
                        f"{location}.{metric.label}",
                        f"{bad[0]!r} is not another non-ratio metric of this intent",
                    )
                    continue
                if any(plain[r or ""].agg == "median" for r in parts):
                    self.fail(
                        "median_misuse", f"{location}.{metric.label}", "a ratio cannot use a median"
                    )
                    continue
                if any(plain[r or ""].agg == "percentile" for r in parts):
                    self.fail(
                        "percentile_misuse",
                        f"{location}.{metric.label}",
                        "a ratio cannot use a percentile",
                    )
                    continue
                # min or max of a date is a date: dividing it errors on Postgres and
                # gives a meaningless number on SQLite.
                dated = [r for r in parts if _is_temporal(plain[r or ""])]
                if dated:
                    self.fail(
                        "ratio_ref",
                        f"{location}.{metric.label}",
                        f"{dated[0]!r} is a date, and a ratio's parts must be numeric",
                    )
                    continue
            if metric.agg == "calc" and not self._calc_refs_ok(metric, plain, location):
                continue
            out.append(metric)
        return out

    def _calc_refs_ok(
        self, metric: PlanMetric, plain: dict[str, PlanMetric], location: str
    ) -> bool:
        """A calc reads two plain metrics, never a ratio or another calc, so arithmetic
        is one level deep (a ratio may still divide a calc by a metric)."""
        loc = f"{location}.{metric.label}"
        parts = (metric.left or "", metric.right or "")
        bad = [r for r in parts if r not in plain or plain[r].agg == "calc"]
        if bad:
            self.fail("calc_ref", loc, f"{bad[0]!r} is not a plain metric of this intent")
            return False
        if any(plain[r].agg == "percentile" for r in parts):
            self.fail("percentile_misuse", loc, "a calc cannot use a percentile")
            return False
        if any(plain[r].agg == "median" for r in parts):
            self.fail("median_misuse", loc, "a calc cannot use a median")
            return False
        dated = [r for r in parts if _is_temporal(plain[r])]
        if dated:
            self.fail(
                "calc_ref", loc, f"{dated[0]!r} is a date, and a calc's parts must be numeric"
            )
            return False
        return True

    def check_group_by(
        self, groups: Sequence[GroupBy], location: str = "group_by"
    ) -> list[PlanGroup]:
        out: list[PlanGroup] = []
        for index, group in enumerate(groups):
            loc = f"{location}[{index}]"
            resolved = self.resolve(group.field, f"{loc}.field")
            if resolved is None:
                continue
            rfield, _ = resolved
            if group.grain is not None and rfield.type not in TEMPORAL_TYPES:
                self.fail("grain_type", loc, f"{group.grain} needs a date field")
                continue
            label = rfield.label if group.grain is None else f"{rfield.label}_{group.grain}"
            if label in {g.label for g in out}:
                self.fail("alias_collision", loc, f"{group.field} is grouped twice")
                continue
            key = self._label_key(rfield) if group.grain is None else None
            shown = key is not None and not self._is_hidden(key)
            out.append(PlanGroup(label, rfield, group.grain, key, shown))
        grouped = {g.field.key for g in out if g.grain is None}
        # A key the intent also groups by on its own is already there.
        return [
            g if g.key is None or g.key.key not in grouped else PlanGroup(g.label, g.field, g.grain)
            for g in out
        ]

    def _key_of(
        self, entity_slug: str, alias: str, is_base: bool, link: str | None = None
    ) -> tuple[ResolvedField, ...]:
        """Every field of the entity's key, in order, on the same join as a field of it.
        Hidden ones too: a key only groups or orders rows here, and is returned only
        when it is visible (`PlanGroup.key_shown`)."""
        entity = self.registry.entities[entity_slug]
        return tuple(
            # The link a field was reached by names its key too, so the keys of one
            # entity reached by two links stay two columns.
            ResolvedField(alias, entity_slug, name, fdef.column, fdef.type, is_base, link=link)
            for name in entity.primary_key
            for fdef in (entity.fields[name],)
        )

    def _is_hidden(self, rfield: ResolvedField) -> bool:
        return self.registry.entities[rfield.entity].fields[rfield.name].hidden

    def _label_key(self, rfield: ResolvedField) -> ResolvedField | None:
        if self.registry.entities[rfield.entity].label != rfield.name:
            return None
        # The registry allows a label only beside a single-field key.
        (key,) = self._key_of(rfield.entity, rfield.alias, rfield.is_base, rfield.link)
        return key

    def check_having(
        self, havings: Sequence[Having], metrics: list[PlanMetric], location: str = "having"
    ) -> list[PlanHaving]:
        out: list[PlanHaving] = []
        labels = {metric.label for metric in metrics}
        for index, having in enumerate(havings):
            loc = f"{location}[{index}]"
            if having.metric not in labels:
                self.fail("unknown_metric", loc, f"no metric labelled {having.metric!r}")
                continue
            metric = next(m for m in metrics if m.label == having.metric)
            if (
                metric.field is not None
                and metric.agg in ("min", "max")
                and (metric.field.type in TEMPORAL_TYPES)
            ):
                # HAVING thresholds are numbers; a date's min or max cannot be compared to one.
                self.fail(
                    "having_type",
                    loc,
                    f"{having.metric} is a {metric.field.type}; having takes numeric metrics",
                )
                continue
            if having.op == "between":
                if having.values is None or len(having.values) != 2 or having.value is not None:
                    self.fail("value_shape", loc, "between takes `values: [low, high]`")
                    continue
                if having.values[0] > having.values[1]:
                    self.fail("reversed_between", loc, "having between is reversed")
                    continue
                out.append(PlanHaving(having.metric, "between", tuple(having.values)))
                continue
            if having.value is None or having.values is not None:
                self.fail("value_shape", loc, f"{having.op} takes one `value`")
                continue
            out.append(PlanHaving(having.metric, having.op, (having.value,)))
        return out

    def _check_select_labels(self, select: list[tuple[int, ResolvedField]]) -> None:
        """A computed value's name is its column and what `order_by` names, so it must not
        be a base field's name or registered alias (ordering would pick the field) or
        another column's. Every label is collected first, so the order of `select` does
        not matter."""
        assert self.base_def is not None
        taken = set(self.base_def.fields) | {
            alias.lower() for fdef in self.base_def.fields.values() for alias in fdef.aliases
        }
        counts = Counter(rfield.label for _, rfield in select)
        reported: set[str] = set()
        for index, rfield in select:
            if rfield.expr is None or rfield.label in reported:
                continue
            loc = f"select[{index}].alias"
            if rfield.label in taken:
                self.fail("alias_collision", loc, f"{rfield.label!r} is a field's name")
            elif counts[rfield.label] > 1:
                self.fail("duplicate_alias", loc, f"{rfield.label!r} is used twice")
            else:
                continue
            reported.add(rfield.label)

    def check_order(
        self,
        metrics: list[PlanMetric],
        groups: list[PlanGroup],
        select: list[ResolvedField] | None = None,
    ) -> list[PlanOrder]:
        out: list[PlanOrder] = []
        metric_labels = {metric.label for metric in metrics}
        computed = {f.label: f for f in select or [] if f.expr is not None}
        for index, order in enumerate(self.intent.order_by):
            loc = f"order_by[{index}]"
            if order.target in computed:
                out.append(PlanOrder(None, computed[order.target], order.direction))
                continue
            if self.intent.intent_type == "row_list":
                resolved = self.resolve(order.target, f"{loc}.target")
                if resolved is not None:
                    out.append(PlanOrder(None, resolved[0], order.direction))
                continue
            if order.target in metric_labels:
                out.append(PlanOrder(order.target, None, order.direction))
                continue
            match = [g for g in groups if order.target in (g.label, _ref(g.field))]
            if not match:
                self.fail(
                    "invalid_order_by",
                    loc,
                    f"{order.target!r} is neither a metric alias nor a group_by field",
                )
                continue
            out.append(PlanOrder(match[0].label, None, order.direction))
        return out

    def check_limit(self) -> int | None:
        limit = self.intent.limit
        if limit is not None and not 0 < limit <= self.row_cap:
            self.fail("limit_out_of_range", "limit", f"limit must be 1..{self.row_cap}")
            return None
        return limit

    def run(self, allow_draft: bool) -> ValidationResult:
        if self.registry.draft and not allow_draft:
            self.fail("draft_registry", "registry", "the registry is a draft; pass allow_draft")
            return ValidationResult(self.issues)
        if not self.check_shape():
            if self.intent.intent_type == "unanswerable" and not self.issues:
                return ValidationResult(refusal_reason=self.intent.unanswerable_reason)
            return ValidationResult(self.issues)
        assert self.intent.entity is not None
        base = self._find_entity(self.intent.entity)
        if base is None:
            self.fail("unknown_entity", "entity", f"no entity {self.intent.entity!r}")
            return ValidationResult(self.issues)
        self.base = base
        self.base_def = self.registry.entities[base]
        self.paths = _shortest_paths(self.registry, base)

        if self.intent.intent_type == "date_series":
            return self.run_series(base)

        selected: list[tuple[int, ResolvedField]] = []
        for index, ref in enumerate(self.intent.select):
            resolved = self.resolve_expr(ref, f"select[{index}]")
            if resolved is not None:
                selected.append((index, resolved[0]))
        self._check_select_labels(selected)
        select = [rfield for _, rfield in selected]
        groups = self.check_group_by(self.intent.group_by)
        per = self.check_per(self.intent.per) if self.intent.per is not None else None
        if per is not None and groups:
            self.check_per_groups(per, groups)
        metrics = self.check_metrics(self.intent.metrics, _group_labels(groups), per=per)
        metrics = self._check_shares(metrics, groups)
        rank = (
            self.check_rank(self.intent.rank_within, metrics, groups, select)
            if self.intent.rank_within is not None
            else None
        )
        where = self.check_filters()
        where_dates = self.check_date_range(where)
        where = self._with_scopes([*where, *where_dates])
        having = self.check_having(self.intent.having, metrics)
        order = self.check_order(metrics, groups, select)
        limit = self.check_limit()
        if self.issues:
            return ValidationResult(self.issues)
        plan = QueryPlan(
            intent_type=self.intent.intent_type,
            base_entity=base,
            base_table=self.base_def.table,
            base_schema=self.base_def.db_schema,
            base_alias=self.base_alias,
            joins=tuple(self.joins),
            select=tuple(select),
            metrics=tuple(metrics),
            where=tuple(where),
            group_by=tuple(groups),
            having=tuple(having),
            order_by=tuple(order),
            limit=limit,
            tiebreak=self._row_tiebreak(),
            per=per,
            rank=rank,
        )
        return ValidationResult(plan=plan)

    def _row_tiebreak(self) -> tuple[ResolvedField, ...]:
        if self.intent.intent_type != "row_list":
            return ()
        return self._key_of(self.base, self.base_alias, is_base=True)

    def run_series(self, base: str) -> ValidationResult:
        assert self.base_def is not None
        where = self.check_filters()
        series = self.check_series(where)
        if self.issues:
            return ValidationResult(self.issues)
        plan = QueryPlan(
            intent_type="date_series",
            base_entity=base,
            base_table=self.base_def.table,
            base_schema=self.base_def.db_schema,
            base_alias=self.base_alias,
            joins=tuple(self.joins),
            select=(),
            metrics=(),
            where=tuple(where),
            group_by=(),
            having=(),
            order_by=(),
            limit=None,
            grain=self.intent.grain,
            series=tuple(series),
        )
        return ValidationResult(plan=plan)


def _group_labels(groups: Sequence[PlanGroup]) -> set[str]:
    return {g.label for g in groups} | {g.key.label for g in groups if g.key and g.key_shown}


def _period_predicates(rfield: ResolvedField, period: tuple[datetime, datetime]) -> list[Predicate]:
    start, end = period
    low: Value = start.date() if rfield.type == "date" else start
    high: Value = end.date() if rfield.type == "date" else end
    if rfield.type == "date" and end != datetime.combine(end.date(), datetime.min.time()):
        # A date column and a mid-day end: include that day.
        high = date.fromordinal(end.date().toordinal() + 1)
    return [Predicate(rfield, "gte", (low,)), Predicate(rfield, "lt", (high,))]


def _is_temporal(metric: PlanMetric) -> bool:
    return (
        metric.agg in ("min", "max")
        and metric.field is not None
        and metric.field.type in TEMPORAL_TYPES
    )


def _is_placeholder(reason: str) -> bool:
    return reason.strip().lower() in _PLACEHOLDER_REASONS


def _family(ftype: str) -> str:
    if ftype in NUMERIC_TYPES:
        return "number"
    if ftype in TEMPORAL_TYPES:
        return "time"
    return ftype


def _ref(rfield: ResolvedField) -> str:
    if rfield.link is not None:
        return f"{rfield.entity}@{rfield.link}.{rfield.name}"
    return f"{rfield.entity}.{rfield.name}"


def _flatten(where: Sequence[WhereItem]) -> list[Predicate]:
    """The predicates of the query's own rows; a related-rows filter has its own."""
    out: list[Predicate] = []
    for item in where:
        if isinstance(item, Predicate):
            out.append(item)
        elif isinstance(item, PredicateGroup):
            out.extend(item.predicates)
    return out


def _leaves(rfield: ResolvedField) -> list[ResolvedField]:
    """The stored fields a value reads: itself, or a computed value's fields."""
    if rfield.expr is None:
        return [rfield]
    return [leaf for part in rfield.parts for leaf in _leaves(part)]


def validate(
    intent: Intent,
    registry: Registry,
    *,
    now: datetime,
    allow_draft: bool = False,
    row_cap: int = DEFAULT_ROW_CAP,
    features: Features = ALL,
) -> ValidationResult:
    """Validate `intent` against `registry`. Never raises for a bad intent."""
    return _Validator(intent, registry, now, row_cap, features).run(allow_draft)
