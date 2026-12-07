"""The SQL builder: a validated `QueryPlan` to a SQLAlchemy Core `Select`.

SQLAlchemy Core only. Identifiers come from the registry (via the plan) and are quoted
by SQLAlchemy; every value is a bound parameter. Joins follow many-to-one edges only
(the validator guarantees it). Calendar grains compile per dialect and return the
period's first day as a DATE on every engine.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CTE,
    BigInteger,
    Boolean,
    ColumnElement,
    Date,
    DateTime,
    Float,
    FromClause,
    Numeric,
    Select,
    String,
    and_,
    bindparam,
    case,
    cast,
    column,
    exists,
    func,
    literal_column,
    or_,
    select,
    table,
    union,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Dialect
from sqlalchemy.exc import CompileError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.elements import Label
from sqlalchemy.sql.functions import FunctionElement
from sqlalchemy.sql.type_api import TypeEngine
from sqlalchemy.types import NullType, TypeDecorator

from askwell.core.registry import NUMERIC_TYPES, TEMPORAL_TYPES, TEXT_NUMBER_PLACEHOLDERS
from askwell.core.validate import (
    PERIOD_LABEL,
    JoinStep,
    PlanExists,
    PlanGroup,
    PlanMetric,
    PlanOrder,
    PlanRelated,
    PlanSeries,
    Predicate,
    PredicateGroup,
    QueryPlan,
    ResolvedField,
)


class _Lenient(TypeDecorator[Any]):
    """A DATE or DATETIME that reads values it cannot parse as they are stored.

    A column's declared type is not a promise about its contents: a DATE column can hold
    integers such as 20010203 (some Spider databases store dates that way). Strict parsing
    would crash the whole query; this returns 20010203 unchanged and still parses real
    dates."""

    cache_ok = True

    def result_processor(self, dialect: Dialect, coltype: object) -> Any:
        strict = self.impl_instance.result_processor(dialect, coltype)
        if strict is None:
            return None

        def process(value: Any) -> Any:
            try:
                return strict(value)
            except (TypeError, ValueError):
                return value

        return process


class LenientDate(_Lenient):
    impl = Date
    cache_ok = True


class LenientDateTime(_Lenient):
    impl = DateTime
    cache_ok = True


_TYPES: dict[str, TypeEngine[Any]] = {
    # BIGINT for every integer field: binding a 64-bit id as INTEGER would narrow it to
    # 32 bits on Postgres. Comparing an INTEGER column with a BIGINT value is exact.
    "integer": BigInteger(),
    "number": Numeric(asdecimal=False),
    "text": String(),
    "boolean": Boolean(),
    "date": LenientDate(),
    "datetime": LenientDateTime(),
}


class _Grain(FunctionElement[Any]):
    type = Date()
    inherit_cache = True
    grain = ""


class GrainDay(_Grain):
    name = "grain_day"
    grain = "day"
    inherit_cache = True


class GrainIsoWeek(_Grain):
    name = "grain_iso_week"
    grain = "iso_week"
    inherit_cache = True


class GrainMonth(_Grain):
    name = "grain_month"
    grain = "month"
    inherit_cache = True


class GrainQuarter(_Grain):
    name = "grain_quarter"
    grain = "quarter"
    inherit_cache = True


class GrainYear(_Grain):
    name = "grain_year"
    grain = "year"
    inherit_cache = True


GRAINS: dict[str, type[_Grain]] = {
    "day": GrainDay,
    "iso_week": GrainIsoWeek,
    "month": GrainMonth,
    "quarter": GrainQuarter,
    "year": GrainYear,
}

# Postgres: date_trunc's 'week' is the ISO week (Monday start).
_PG_UNITS = {"iso_week": "week", "month": "month", "quarter": "quarter", "year": "year"}


@compiles(_Grain, "postgresql")
def _grain_pg(element: _Grain, compiler: SQLCompiler, **kw: Any) -> str:
    expr = compiler.process(element.clauses, **kw)
    if element.grain == "day":
        return f"CAST({expr} AS DATE)"
    return f"CAST(date_trunc('{_PG_UNITS[element.grain]}', {expr}) AS DATE)"


@compiles(_Grain, "sqlite")
def _grain_sqlite(element: _Grain, compiler: SQLCompiler, **kw: Any) -> str:
    expr = compiler.process(element.clauses, **kw)
    if element.grain == "day":
        return f"date({expr})"
    if element.grain == "iso_week":
        # 'weekday 0' moves forward to Sunday (or stays); 6 days back is that ISO Monday.
        return f"date({expr}, 'weekday 0', '-6 days')"
    if element.grain == "month":
        return f"date({expr}, 'start of month')"
    if element.grain == "quarter":
        back = f"((CAST(strftime('%m', {expr}) AS INTEGER) - 1) % 3)"
        return f"date({expr}, 'start of month', '-' || {back} || ' months')"
    return f"date({expr}, 'start of year')"


@compiles(_Grain)
def _grain_other(element: _Grain, compiler: SQLCompiler, **kw: Any) -> str:
    raise CompileError(f"calendar grains are not implemented for {compiler.dialect.name}")


class AsDatetime(FunctionElement[Any]):
    """An operand normalised to a datetime: CAST AS TIMESTAMP on Postgres; on SQLite,
    one text format with microseconds, whatever format the stored DATE or DATETIME text
    uses."""

    type = DateTime()
    name = "as_datetime"
    inherit_cache = True


@compiles(AsDatetime, "postgresql")
def _as_datetime_pg(element: AsDatetime, compiler: SQLCompiler, **kw: Any) -> str:
    return f"CAST({compiler.process(element.clauses, **kw)} AS TIMESTAMP)"


def _sqlite_canonical_datetime(x: str) -> str:
    """SQLite text for `x` as 'YYYY-MM-DD HH:MM:SS.ffffff' in UTC, whatever format it was
    stored in: a space or 'T', with or without a fraction, a 'Z' or a +HH:MM offset, or a
    plain DATE. strftime converts the offset to UTC, but its %f stops at milliseconds, so
    the stored fraction (without any zone suffix) is padded to six digits instead."""
    raw = f"substr({x}, instr({x}, '.') + 1)"
    no_z = f"replace({raw}, 'Z', '')"
    no_plus = f"substr({no_z}, 1, instr({no_z} || '+', '+') - 1)"
    digits = f"substr({no_plus}, 1, instr({no_plus} || '-', '-') - 1)"
    fraction = (
        f"CASE WHEN instr({x}, '.') > 0 THEN substr({digits} || '000000', 1, 6) ELSE '000000' END"
    )
    canonical = f"(strftime('%Y-%m-%d %H:%M:%S', {x}) || '.' || {fraction})"
    # strftime gives NULL for text it cannot read; keep the stored text instead, so an
    # odd value still counts, groups and compares as itself rather than vanishing.
    return f"COALESCE({canonical}, {x})"


@compiles(AsDatetime, "sqlite")
def _as_datetime_sqlite(element: AsDatetime, compiler: SQLCompiler, **kw: Any) -> str:
    return _sqlite_canonical_datetime(compiler.process(element.clauses, **kw))


class SqliteDatetimeText(FunctionElement[Any]):
    """A DATETIME operand in a filter. On SQLite, timestamps are text and compare as
    text, so '10:30:00' and '10:30:00.000000' differ; this puts both sides in one format.
    Elsewhere it is the operand unchanged (Postgres compares real timestamps)."""

    type = LenientDateTime()  # an unreadable stored value comes back as stored
    name = "sqlite_datetime_text"
    inherit_cache = True


@compiles(SqliteDatetimeText, "sqlite")
def _datetime_text_sqlite(element: SqliteDatetimeText, compiler: SQLCompiler, **kw: Any) -> str:
    return _sqlite_canonical_datetime(compiler.process(element.clauses, **kw))


@compiles(SqliteDatetimeText)
def _datetime_text_other(element: SqliteDatetimeText, compiler: SQLCompiler, **kw: Any) -> str:
    return compiler.process(element.clauses, **kw)


@compiles(AsDatetime)
def _as_datetime_other(element: AsDatetime, compiler: SQLCompiler, **kw: Any) -> str:
    raise CompileError(f"datetime normalisation is not implemented for {compiler.dialect.name}")


class BinaryText(FunctionElement[Any]):
    """A text value compared byte by byte, whatever the column's own collation: two
    different strings never tie, and they sort the same on SQLite and Postgres."""

    type = String()
    name = "binary_text"
    inherit_cache = True


@compiles(BinaryText, "sqlite")
def _binary_text_sqlite(element: BinaryText, compiler: SQLCompiler, **kw: Any) -> str:
    return f"({compiler.process(element.clauses, **kw)} COLLATE BINARY)"


@compiles(BinaryText, "postgresql")
def _binary_text_pg(element: BinaryText, compiler: SQLCompiler, **kw: Any) -> str:
    return f'({compiler.process(element.clauses, **kw)} COLLATE "C")'


@compiles(BinaryText)
def _binary_text_other(element: BinaryText, compiler: SQLCompiler, **kw: Any) -> str:
    raise CompileError(f"binary text comparison is not implemented for {compiler.dialect.name}")


class DaysBetween(FunctionElement[Any]):
    """Days from the first operand to the second, with fractions, per dialect."""

    type = Float()
    name = "days_between"
    inherit_cache = True


@compiles(DaysBetween, "sqlite")
def _days_between_sqlite(element: DaysBetween, compiler: SQLCompiler, **kw: Any) -> str:
    start, end = (compiler.process(c, **kw) for c in element.clauses)
    return f"(julianday({end}) - julianday({start}))"


@compiles(DaysBetween, "postgresql")
def _days_between_postgres(element: DaysBetween, compiler: SQLCompiler, **kw: Any) -> str:
    start, end = (compiler.process(c, **kw) for c in element.clauses)
    # As timestamps, so a DATE and a DATETIME subtract alike; seconds over a day's.
    return (
        f"(EXTRACT(EPOCH FROM (CAST({end} AS TIMESTAMP) - CAST({start} AS TIMESTAMP))) / 86400.0)"
    )


@compiles(DaysBetween)
def _days_between_other(element: DaysBetween, compiler: SQLCompiler, **kw: Any) -> str:
    raise CompileError(f"days_between is not implemented for {compiler.dialect.name}")


class _Tables:
    def __init__(
        self,
        plan: QueryPlan | None = None,
        *,
        base: tuple[str, str, str | None] | None = None,
        joins: tuple[JoinStep, ...] = (),
        fields: list[ResolvedField] | None = None,
        keys: dict[str, list[str]] | None = None,
        rename: dict[str, str] | None = None,
    ) -> None:
        """The tables of `plan`, or of a subquery: `base` is (alias, table, schema),
        `fields` the fields it reads, `keys` extra columns by alias, and `rename` gives a
        table a different SQL alias than its plan alias (a subquery over the same
        table as the outer query)."""
        if plan is not None:
            base = (plan.base_alias, plan.base_table, plan.base_schema)
            joins = plan.joins
            fields = _fields(plan)
            keys = {
                plan.base_alias: [e.parent_column for e in plan.where if isinstance(e, PlanExists)]
                + [m.related.rows.parent_column for m in plan.metrics if m.related is not None]
            }
        assert base is not None
        base_alias, base_table, base_schema = base
        columns: dict[str, dict[str, TypeEngine[Any]]] = {base_alias: {}}
        names: dict[str, tuple[str, str | None]] = {base_alias: (base_table, base_schema)}
        for join in joins:
            names[join.alias] = (join.table, join.db_schema)
            columns.setdefault(join.parent_alias, {}).setdefault(join.parent_column, NullType())
            columns.setdefault(join.alias, {}).setdefault(join.column, NullType())
        for alias, extra in (keys or {}).items():
            for name in extra:
                columns.setdefault(alias, {}).setdefault(name, NullType())
        for rfield in (leaf for f in fields or [] for leaf in _leaves(f)):
            stored = String() if rfield.text_number else _TYPES[rfield.type]
            columns.setdefault(rfield.alias, {})[rfield.column] = stored
        self.base = base
        self.tables: dict[str, FromClause] = {}
        for alias, (name, schema) in names.items():
            cols = [column(c, t) for c, t in sorted(columns.get(alias, {}).items())]
            sql_alias = (rename or {}).get(alias, alias)
            self.tables[alias] = table(name, *cols, schema=schema).alias(sql_alias)

    def col(self, rfield: ResolvedField) -> ColumnElement[Any]:
        if rfield.expr is not None:
            return self._computed(rfield)
        raw = self.tables[rfield.alias].c[rfield.column]
        if not rfield.text_number:
            return raw
        # Placeholder text reads as NULL on both engines: SQLite would cast 'null' to 0
        # without an error, Postgres would fail the whole query.
        placeholder = func.trim(raw).in_(
            [bindparam(None, p, type_=String()) for p in TEXT_NUMBER_PLACEHOLDERS]
        )
        return cast(case((placeholder, None), else_=raw), Float)

    def _computed(self, rfield: ResolvedField) -> ColumnElement[Any]:
        if rfield.expr == "days_between":
            start = self.col(rfield.parts[0])
            end = (
                self.col(rfield.parts[1])
                if rfield.now is None
                else bindparam(None, rfield.now, type_=DateTime())
            )
            return DaysBetween(start, end)
        # As floats, so two integer fields do not make an integer expression: Postgres
        # would then compare it with a fractional value as an integer.
        left, right = (cast(self.col(part), Float) for part in rfield.parts)
        if rfield.expr == "multiply":
            return left * right
        if rfield.expr == "subtract":
            return left - right
        if rfield.expr == "add":
            return left + right
        raise ValueError(f"unknown expression {rfield.expr!r}")

    def value(self, rfield: ResolvedField) -> ColumnElement[Any]:
        """The field as compared, aggregated, grouped or ordered. A DATETIME gets one
        canonical text form on SQLite (a no-op elsewhere), so equal instants stored in
        different text formats are equal. Selected columns use `col` and come back as
        stored."""
        raw = self.col(rfield)
        return SqliteDatetimeText(raw) if rfield.type == "datetime" else raw


def _leaves(rfield: ResolvedField) -> list[ResolvedField]:
    """The stored fields a value reads: itself, or a computed value's fields."""
    if rfield.expr is None:
        return [rfield]
    return [leaf for part in rfield.parts for leaf in _leaves(part)]


def _fields(plan: QueryPlan) -> list[ResolvedField]:
    out: list[ResolvedField] = list(plan.select)
    out += [m.field for m in plan.metrics if m.field is not None]
    out += [g.field for g in plan.group_by]
    out += [g.key for g in plan.group_by if g.key is not None]
    out += [o.field for o in plan.order_by if o.field is not None]
    out += plan.tiebreak
    if plan.rank is not None:
        out += plan.rank.fields
        out += [o.field for o in plan.rank.order_by if o.field is not None]
    for series in plan.series:
        out.append(series.date_field)
        if series.metric.field is not None:
            out.append(series.metric.field)
    predicates = [p for m in plan.metrics for p in m.where]
    predicates += [p for series in plan.series for p in series.where]
    for item in plan.where:
        if isinstance(item, PlanExists):
            continue  # its own tables (_exists)
        predicates += item.predicates if isinstance(item, PredicateGroup) else (item,)
    for predicate in predicates:
        out.append(predicate.field)
        if predicate.other is not None:
            out.append(predicate.other)
    return out


def _required_aliases(plan: QueryPlan) -> set[str]:
    """Table aliases a row must have a match in. A join used only inside `any_of`
    groups is optional: an inner join there would drop rows that satisfy another branch
    of the OR (an urgent work order with no technician). Select, metrics, group_by and
    AND filters keep inner-join semantics; ORDER BY alone never makes a join required.
    A metric's own `where` never makes a join required either: it picks rows for that
    metric only, and an inner join would drop rows from every other metric."""
    used: list[ResolvedField] = list(plan.select)
    used += [m.field for m in plan.metrics if m.field is not None]
    used += [g.field for g in plan.group_by]
    # A row list's ranking groups join like group_by fields; its order, like ORDER BY.
    used += plan.rank.fields if plan.rank is not None else ()
    # ORDER BY is not listed: sorting by a field from an optional join must not turn it
    # into an inner join and drop the rows the OR kept (they sort with NULLs).
    for item in plan.where:
        if isinstance(item, PlanExists) or (
            isinstance(item, PredicateGroup) and item.mode == "any_of"
        ):
            continue
        predicates = item.predicates if isinstance(item, PredicateGroup) else (item,)
        for predicate in predicates:
            used.append(predicate.field)
            if predicate.other is not None:
                used.append(predicate.other)
    return _with_parents(plan, used)


def _with_parents(
    plan: QueryPlan | None, used: list[ResolvedField], joins: tuple[JoinStep, ...] = ()
) -> set[str]:
    parents = {join.alias: join.parent_alias for join in (plan.joins if plan else joins)}
    required: set[str] = set()
    for rfield in (leaf for f in used for leaf in _leaves(f)):
        alias: str | None = rfield.alias
        while alias is not None and alias not in required:
            required.add(alias)
            alias = parents.get(alias)
    return required


def _bind(value: Any, col: ColumnElement[Any]) -> ColumnElement[Any]:
    """A bound parameter typed like its column. Passing a bare Python value lets
    SQLAlchemy render some values (booleans) as SQL literals; this never does."""
    return bindparam(None, value, type_=col.type)


def _comparison_operands(
    tables: _Tables, predicate: Predicate
) -> tuple[ColumnElement[Any], ColumnElement[Any]]:
    assert predicate.other is not None
    if {predicate.field.type, predicate.other.type} == {"date", "datetime"}:
        # A DATE against a DATETIME: compare both as datetimes (a DATE is its midnight).
        return AsDatetime(tables.col(predicate.field)), AsDatetime(tables.col(predicate.other))
    return tables.value(predicate.field), tables.value(predicate.other)


def _scope_aggregate(tables: _Tables, predicate: Predicate) -> ColumnElement[Any]:
    """The aggregate of the predicate's field over the base rows its scope selects: the
    same base table again under its own SQL alias, never correlated with the outer row."""
    alias = tables.base[0]
    fields = [predicate.field]
    for item in predicate.scope:
        for p in item.predicates if isinstance(item, PredicateGroup) else (item,):
            fields += [p.field] + ([p.other] if p.other is not None else [])
    inner = _Tables(base=tables.base, fields=fields, rename={alias: f"{alias}_agg"})
    stmt = select(getattr(func, predicate.of or "")(inner.value(predicate.field)))
    stmt = stmt.select_from(inner.tables[alias])
    conditions = _shared_where_items(inner, predicate.scope)
    if conditions:
        stmt = stmt.where(and_(*conditions))
    return stmt.scalar_subquery()


def _predicate(tables: _Tables, predicate: Predicate) -> ColumnElement[bool]:
    op = predicate.op
    if predicate.of is not None:
        col = tables.value(predicate.field)
        rhs = _scope_aggregate(tables, predicate)
    elif predicate.other is not None:
        col, rhs = _comparison_operands(tables, predicate)
    else:
        raw = tables.col(predicate.field)

        def bound(value: Any) -> ColumnElement[Any]:
            if predicate.field.type == "datetime":
                return SqliteDatetimeText(_bind(value, raw))
            return _bind(value, raw)

        col = SqliteDatetimeText(raw) if predicate.field.type == "datetime" else raw
        if op == "is_null":
            col = raw
        single = op in ("eq", "neq", "gt", "gte", "lt", "lte")
        rhs = bound(predicate.values[0]) if single else None
        if op == "between":
            return col.between(bound(predicate.values[0]), bound(predicate.values[1]))
        if op == "in":
            return col.in_([bound(v) for v in predicate.values])
    if op == "eq":
        return col == rhs
    if op == "neq":
        return col != rhs
    if op == "gt":
        return col > rhs
    if op == "gte":
        return col >= rhs
    if op == "lt":
        return col < rhs
    if op == "lte":
        return col <= rhs
    if op == "between":
        return col.between(_bind(predicate.values[0], col), _bind(predicate.values[1], col))
    if op == "in":
        return col.in_([_bind(v, col) for v in predicate.values])
    if op == "is_null":
        return col.is_(None) if predicate.values[0] else col.is_not(None)
    if op == "ilike_contains":
        return col.icontains(predicate.values[0], autoescape=True)
    raise ValueError(f"unknown operator {op!r}")


def _metric(tables: _Tables, metric: PlanMetric) -> ColumnElement[Any]:
    if metric.field is None and not metric.where:
        return func.count()
    # A code constant, not a value: rendered as text so only user values are bound.
    col: ColumnElement[Any] = (
        literal_column("1", BigInteger()) if metric.field is None else tables.value(metric.field)
    )
    if metric.where:
        # No FILTER (WHERE …): CASE runs the same on Postgres and SQLite. Rows that do
        # not match give NULL, which every aggregate skips.
        col = case((and_(*[_predicate(tables, p) for p in metric.where]), col))
    arg = col.distinct() if metric.distinct else col
    if metric.agg in ("count", "count_distinct"):
        return func.count(arg)
    return getattr(func, metric.agg)(arg)


class _FloorPosition(FunctionElement[int]):
    type = BigInteger()
    inherit_cache = True


@compiles(_FloorPosition, "sqlite")
def _floor_position_sqlite(element: _FloorPosition, compiler: SQLCompiler, **kw: Any) -> str:
    # The position is nonnegative for a nonempty sample. SQLite truncates on cast,
    # even when built without the optional math functions.
    return compiler.process(cast(next(iter(element.clauses)), BigInteger()), **kw)


@compiles(_FloorPosition, "postgresql")
def _floor_position_pg(element: _FloorPosition, compiler: SQLCompiler, **kw: Any) -> str:
    return compiler.process(func.floor(next(iter(element.clauses))), **kw)


def _statistic_query(
    source: FromClause,
    value: ColumnElement[Any],
    parts: list[ColumnElement[Any]],
    conditions: list[ColumnElement[bool]],
    percentile: float | None,
) -> Select[Any]:
    """For percentile p, interpolate linearly at zero-based position (n - 1) * p/100
    among sorted non-null values, as percentile_cont does. At p=50 use median's
    average of the middle values so both metrics produce exactly the same result."""
    ranked = (
        select(
            *(part.label(f"g{i}") for i, part in enumerate(parts)),
            value.label("sample"),
            func.row_number()
            .over(partition_by=parts, order_by=value.asc().nulls_last())
            .label("rn"),
            func.count(value).over(partition_by=parts).label("n"),
        )
        .select_from(source)
        .where(*conditions)
        .correlate(None)
        .subquery()
    )
    group = [ranked.c[f"g{i}"] for i in range(len(parts))]
    sample = cast(ranked.c.sample, Float)
    n, rn = ranked.c.n, ranked.c.rn
    one = literal_column("1", BigInteger())
    two = literal_column("2", BigInteger())
    if percentile is None or percentile == 50:
        middle = rn.in_([(n + one) // two, (n + two) // two])
        result = func.avg(case((middle, sample)))
    else:
        p = bindparam(None, percentile / 100, type_=Float())
        position = (n - one) * p
        lower = _FloorPosition(position)
        fraction = position - lower
        low = func.max(case((rn == lower + one, sample)))
        high = func.max(case((rn == lower + two, sample)))
        result = case((func.max(fraction) == 0, low), else_=low + func.max(fraction) * (high - low))
    columns = [*group, result.label("value")]
    return select(*columns).group_by(*group)


def _join_statistic(
    source: FromClause,
    statistic: Select[Any],
    parts: list[ColumnElement[Any]],
) -> tuple[FromClause, ColumnElement[Any]]:
    stat = statistic.subquery()
    match = and_(*(part.is_not_distinct_from(stat.c[f"g{i}"]) for i, part in enumerate(parts)))
    # The statistic has one row per group. MAX reads that group's value once, even
    # when the source also has detail rows for other aggregates.
    return source.outerjoin(stat, match), func.max(stat.c.value)


_STATISTICS = frozenset({"median", "percentile"})


def _median(
    source: FromClause, value: ColumnElement[Any], conditions: list[ColumnElement[bool]]
) -> ColumnElement[Any]:
    ranked = (
        select(
            value.label("sample"),
            func.row_number().over(order_by=value).label("row_number"),
            func.count().over().label("sample_count"),
        )
        .select_from(source)
        .where(*conditions, value.is_not(None))
        .correlate(None)
        .subquery()
    )
    n = ranked.c.sample_count
    two = literal_column("2", BigInteger())
    # Integer division selects both middle rows for even samples and one for odd samples.
    lower = (n + literal_column("1", BigInteger())) // two
    upper = (n + two) // two
    return (
        select(func.avg(cast(ranked.c.sample, Float)))
        .where(ranked.c.row_number.in_([lower, upper]))
        .scalar_subquery()
    )


def _calc(exprs: dict[str, ColumnElement[Any]], metric: PlanMetric) -> ColumnElement[Any]:
    """Two metrics combined, in floating point like a ratio; dividing by 0 gives NULL."""
    left = cast(exprs[metric.left or ""], Float)
    right = cast(exprs[metric.right or ""], Float)
    if metric.op == "add":
        return left + right
    if metric.op == "subtract":
        return left - right
    if metric.op == "multiply":
        return left * right
    if metric.op == "divide":
        return left / func.nullif(right, literal_column("0"), type_=Float)
    raise ValueError(f"unknown calc {metric.op!r}")


def _related_totals(related: PlanRelated, agg: str, name: str) -> FromClause:
    """One row per base key that has related rows: the key (`k`) and its count or sum
    (`v`). Grouped by the key, so joining it to the base rows never multiplies them."""
    rows = related.rows
    fields = [f for p in rows.where for f in (p.field, p.other) if f is not None]
    if related.field is not None:
        fields.append(related.field)
    inner = _Tables(
        base=(rows.alias, rows.table, rows.db_schema),
        joins=rows.joins,
        fields=fields,
        keys={rows.link_alias: [rows.column]},
    )
    source = _related_source(inner, rows)
    key = inner.tables[rows.link_alias].c[rows.column]
    if related.field is None:
        value: ColumnElement[Any] = func.count()
    elif agg == "count":
        value = func.count(inner.value(related.field))
    else:
        value = func.sum(inner.value(related.field))
    stmt = select(key.label("k"), value.label("v")).select_from(source)
    if rows.where:
        stmt = stmt.where(and_(*(_predicate(inner, p) for p in rows.where)))
    return stmt.group_by(key).subquery(name)


def _related_total(totals: FromClause, metric: PlanMetric) -> ColumnElement[Any]:
    """The base rows' totals summed over each group, a base row with none counting 0.
    A count, or a sum of integers, is cast back to an integer: Postgres sums integers as
    NUMERIC, which would come back as a Decimal where SQLite gives an int."""
    assert metric.related is not None
    zero = literal_column("0", BigInteger())
    total = func.sum(func.coalesce(totals.c.v, zero))
    if metric.agg == "count":
        return cast(func.coalesce(total, zero), BigInteger)
    rfield = metric.related.field
    if rfield is not None and rfield.type == "integer" and not rfield.text_number:
        return cast(total, BigInteger)
    return total


def _ratio(exprs: dict[str, ColumnElement[Any]], metric: PlanMetric) -> ColumnElement[Any]:
    """numerator * scale / NULLIF(denominator, 0), in floating point: Postgres would
    divide two counts as integers, and a zero denominator must give NULL, not an error.
    The constants are rendered as text, so only user values are ever bound."""
    numerator = cast(exprs[metric.numerator or ""], Float)
    if metric.as_percent:
        numerator = numerator * literal_column("100")
    return numerator / func.nullif(exprs[metric.denominator or ""], literal_column("0"))


def _group_parts(tables: _Tables, group: PlanGroup) -> list[ColumnElement[Any]]:
    """What a group is grouped by: its key (beside a label), then its value."""
    parts = [tables.value(group.key)] if group.key is not None else []
    expr = tables.value(group.field)
    parts.append(GRAINS[group.grain](expr) if group.grain is not None else expr)
    return parts


def _within(plan: QueryPlan, tables: _Tables, labels: tuple[str, ...]) -> list[ColumnElement[Any]]:
    return [p for g in plan.group_by if g.label in labels for p in _group_parts(tables, g)]


def _share(
    plan: QueryPlan, tables: _Tables, exprs: dict[str, ColumnElement[Any]], metric: PlanMetric
) -> ColumnElement[Any]:
    """A group's metric over its total across the groups that share its `within` values
    (all groups when there are none), in floating point; a total of 0 gives NULL. A
    window over the grouped rows, so the total never multiplies or drops a row."""
    part = exprs[metric.of or ""]
    value = cast(part, Float)
    if metric.as_percent:
        value = value * literal_column("100")
    partition = _within(plan, tables, metric.within) or None
    total = cast(func.sum(part).over(partition_by=partition), Float)
    return value / func.nullif(total, literal_column("0"), type_=Float)


def _threshold(value: float) -> ColumnElement[Any]:
    """A HAVING threshold, bound as NUMERIC whatever the aggregate's type: binding it
    with count()'s INTEGER type would cast 1.5 to 2 on Postgres."""
    return bindparam(None, value, type_=Numeric(asdecimal=False))


def _compare(expr: ColumnElement[Any], op: str, values: tuple[float, ...]) -> ColumnElement[bool]:
    if op == "between":
        return expr.between(_threshold(values[0]), _threshold(values[1]))
    value = _threshold(values[0])
    comparisons = {
        "eq": expr == value,
        "neq": expr != value,
        "gt": expr > value,
        "gte": expr >= value,
        "lt": expr < value,
        "lte": expr <= value,
    }
    return comparisons[op]


def _label(labelled: dict[str, ColumnElement[Any]], label: str, expr: ColumnElement[Any]) -> None:
    if label in labelled:
        # The validator rejects this (alias_collision); never let one label shadow another.
        raise ValueError(f"duplicate output label {label!r}")
    labelled[label] = expr


def _source(plan: QueryPlan, tables: _Tables, required: set[str]) -> FromClause:
    source = tables.tables[plan.base_alias]
    for join in plan.joins:
        parent = tables.tables[join.parent_alias]
        child = tables.tables[join.alias]
        source = source.join(
            child,
            parent.c[join.parent_column] == child.c[join.column],
            isouter=join.alias not in required,
        )
    return source


def _related_source(inner: _Tables, rows: PlanExists) -> FromClause:
    """The related rows and their many-to-one joins, outer: a related row whose link is
    empty is kept, so a condition such as "its technician's name is empty" can hold for
    it. A condition on a joined field that needs a value still drops it, as an inner
    join would."""
    source = inner.tables[rows.alias]
    for join in rows.joins:
        parent = inner.tables[join.parent_alias]
        child = inner.tables[join.alias]
        source = source.outerjoin(child, parent.c[join.parent_column] == child.c[join.column])
    return source


def _exists(tables: _Tables, item: PlanExists) -> ColumnElement[bool]:
    """EXISTS (or NOT EXISTS) a related row: its own tables (`_related_source`), each of
    its conditions, and tied to the outer base row by its key."""
    fields = [f for p in item.where for f in (p.field, p.other) if f is not None]
    inner = _Tables(
        base=(item.alias, item.table, item.db_schema),
        joins=item.joins,
        fields=fields,
        keys={item.link_alias: [item.column]},
    )
    source = _related_source(inner, item)
    outer = tables.tables[tables.base[0]]
    link = inner.tables[item.link_alias].c[item.column] == outer.c[item.parent_column]
    conditions = [link, *(_predicate(inner, p) for p in item.where)]
    one: ColumnElement[Any] = literal_column("1", BigInteger())
    found = exists(select(one).select_from(source).where(and_(*conditions)))
    return ~found if item.none else found


def _shared_where(tables: _Tables, plan: QueryPlan) -> list[ColumnElement[bool]]:
    return _shared_where_items(tables, plan.where)


def _shared_where_items(
    tables: _Tables, where: tuple[Predicate | PredicateGroup | PlanExists, ...]
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    for item in where:
        if isinstance(item, PlanExists):
            conditions.append(_exists(tables, item))
        elif isinstance(item, PredicateGroup):
            parts = [_predicate(tables, p) for p in item.predicates]
            conditions.append(or_(*parts) if item.mode == "any_of" else and_(*parts))
        else:
            conditions.append(_predicate(tables, item))
    return conditions


def _series_part(plan: QueryPlan, series: PlanSeries, index: int) -> CTE:
    """One series as (period, value), grouped by its own date field. Its own tables, so
    each subquery joins only what it needs to inner-join."""
    tables = _Tables(plan)
    used: list[ResolvedField] = [series.date_field, *(p.field for p in series.where)]
    if series.metric.field is not None:
        used.append(series.metric.field)
    for item in plan.where:
        if isinstance(item, PlanExists) or (
            isinstance(item, PredicateGroup) and item.mode == "any_of"
        ):
            continue
        predicates = item.predicates if isinstance(item, PredicateGroup) else (item,)
        used += [p.field for p in predicates]
        used += [p.other for p in predicates if p.other is not None]
    used += [p.other for p in series.where if p.other is not None]
    source = _source(plan, tables, _with_parents(plan, used))
    period = GRAINS[plan.grain or ""](tables.value(series.date_field))
    conditions = _shared_where(tables, plan)
    conditions += [_predicate(tables, p) for p in series.where]
    # A row with no date in this series belongs to no period.
    conditions.append(tables.col(series.date_field).is_not(None))
    if series.metric.agg in _STATISTICS:
        assert series.metric.field is not None
        value = tables.value(series.metric.field)
        stat = _statistic_query(source, value, [period], conditions, series.metric.percentile)
        stmt = stat.with_only_columns(
            stat.selected_columns.g0.label(PERIOD_LABEL), stat.selected_columns.value
        )
    else:
        stmt = (
            select(period.label(PERIOD_LABEL), _metric(tables, series.metric).label("value"))
            .select_from(source)
            .where(and_(*conditions))
            .group_by(period)
        )
    # A CTE, not a subquery: the series is read twice (for the periods and for its
    # values), and a subquery would be written out, and run, twice.
    return stmt.cte(f"s{index}")


def _build_series(plan: QueryPlan) -> Select[Any]:
    """Each series is its own grouped subquery, left-joined to the union of every
    series' periods. No FULL OUTER JOIN and no generate_series, so it runs on SQLite
    and Postgres alike. A period missing from a count series is 0; from any other
    aggregate, NULL."""
    parts = [_series_part(plan, series, i) for i, series in enumerate(plan.series)]
    if len(parts) == 1:
        periods: FromClause = parts[0]
    else:
        periods = union(*[select(part.c[PERIOD_LABEL]) for part in parts]).subquery("periods")
    period = periods.c[PERIOD_LABEL]
    source: FromClause = periods
    columns: list[ColumnElement[Any]] = [period.label(PERIOD_LABEL)]
    for part, series in zip(parts, plan.series, strict=True):
        if part is not periods:
            source = source.outerjoin(part, part.c[PERIOD_LABEL] == period)
        value: ColumnElement[Any] = part.c.value
        if series.metric.agg in ("count", "count_distinct"):
            value = func.coalesce(value, literal_column("0"))
        columns.append(value.label(series.label))
    return select(*columns).select_from(source).order_by(period)


ORDER_PREFIX = "_order_"  # labels are slugs, which start with a letter, so never collide

# Two ordering values within this distance tie: the eval scorer's tolerance, so a float
# sum that differs in its last bits between Postgres and SQLite still counts as a tie.
TIE_TOLERANCE = 1e-6


def peeks(plan: QueryPlan, row_cap: int) -> bool:
    """Whether a run fetches one row past the limit, to see if it ties with the last."""
    return (
        plan.intent_type != "date_series"
        and plan.limit is not None
        and bool(plan.order_by)
        and plan.limit < row_cap
    )


def _hidden_order_index(plan: QueryPlan, index: int) -> bool:
    """A row-list ORDER BY field that is not also selected needs its own column to be
    compared."""
    item = plan.order_by[index]
    return item.field is not None and all(f.key != item.field.key for f in plan.select)


def tie_labels(plan: QueryPlan) -> list[str]:
    """The output column of each ORDER BY item, in order."""
    labels: list[str] = []
    for index, item in enumerate(plan.order_by):
        if item.field is None:
            labels.append(item.label or "")
        elif _hidden_order_index(plan, index):
            labels.append(f"{ORDER_PREFIX}{index}")
        else:
            labels.append(item.field.label)
    return labels


def values_tie(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    numeric = (int, float, Decimal)
    both_numbers = isinstance(a, numeric) and isinstance(b, numeric)
    if both_numbers and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(float(a) - float(b)) <= TIE_TOLERANCE
    return bool(a == b)


def build(plan: QueryPlan, *, peek: bool = False, flag_ties: bool = False) -> Select[Any]:
    """`peek` fetches one row past the limit, and adds a column for each row-list
    ORDER BY field that is not selected, so the caller can tell whether the next row
    ties with the last one. The caller drops both (`peeks`, `tie_labels`).

    `flag_ties`, for a plan with a ranking, adds the `TIE_LABEL` column: 1 on a group's
    last kept row when the group's next row ties with it. The caller drops it too."""
    if plan.intent_type == "date_series":
        return _build_series(plan)
    if plan.per is not None:
        return _build_per(plan, peek=peek)
    if plan.rank is not None or any(m.agg == "share" for m in plan.metrics):
        return _build_windowed(plan, peek=peek, flag_ties=flag_ties)
    return _build_rows(plan, peek=peek)


def _build_per(plan: QueryPlan, *, peek: bool) -> Select[Any]:
    assert plan.per is not None
    carried = [replace(group, label=f"_pg{i}", key=None) for i, group in enumerate(plan.group_by)]
    carried += [
        PlanGroup(f"_pk{i}", group.key, None)
        for i, group in enumerate(plan.group_by)
        if group.key is not None
    ]
    inner = replace(
        plan,
        intent_type="grouped_summary",
        metrics=plan.per.metrics,
        group_by=(*plan.per.group_by, *carried),
        having=plan.per.having,
        per=None,
    )
    groups = _build_rows(inner, per_stage=True).cte(_per_cte_name(inner))
    source: FromClause = groups
    columns: list[ColumnElement[Any]] = []
    group_exprs: list[ColumnElement[Any]] = []
    labelled: dict[str, ColumnElement[Any]] = {}
    for index, group in enumerate(plan.group_by):
        if group.key is not None:
            key = groups.c[f"_pk{index}"]
            group_exprs.append(key)
            if group.key_shown:
                columns.append(key.label(group.key.label))
        expr = groups.c[f"_pg{index}"]
        group_exprs.append(expr)
        columns.append(expr.label(group.label))
        labelled[group.label] = expr

    for metric in plan.metrics:
        if metric.per_field is None:
            expr = func.count()
        elif metric.agg in _STATISTICS:
            value = groups.c[metric.per_field]
            if group_exprs:
                statistic = _statistic_query(groups, value, group_exprs, [], metric.percentile)
                source, expr = _join_statistic(source, statistic, group_exprs)
            elif metric.percentile is None or metric.percentile == 50:
                expr = _median(groups, value, [])
            else:
                expr = _statistic_query(groups, value, [], [], metric.percentile).scalar_subquery()
        else:
            expr = getattr(func, metric.agg)(groups.c[metric.per_field])
        columns.append(expr.label(metric.label))
        labelled[metric.label] = expr

    stmt = select(*columns)
    if group_exprs or any(m.agg not in _STATISTICS for m in plan.metrics):
        stmt = stmt.select_from(source)
    if group_exprs:
        stmt = stmt.group_by(*group_exprs)
        stmt = _apply_having(stmt, labelled, plan)
        stmt = _order_summary(stmt, labelled, group_exprs, plan)
    return _apply_limit(stmt, plan, peek)


def _per_cte_name(plan: QueryPlan) -> str:
    tables = {plan.base_table.casefold()}
    tables.update(join.table.casefold() for join in plan.joins)
    for item in plan.where:
        if isinstance(item, PlanExists):
            tables.add(item.table.casefold())
            tables.update(join.table.casefold() for join in item.joins)
    # SQLite resolves the CTE name case-insensitively, even inside its own SELECT.
    name = "per"
    suffix = 1
    while name in tables:
        name = f"per_{suffix}"
        suffix += 1
    return name


@dataclass(frozen=True)
class _Core:
    """A query's rows before HAVING, ORDER BY and LIMIT: its select, from, where and
    group by, with each output expression by label."""

    tables: _Tables
    stmt: Select[Any]
    labelled: dict[str, ColumnElement[Any]]
    group_exprs: list[ColumnElement[Any]]
    metric_exprs: dict[str, ColumnElement[Any]]


def _core(plan: QueryPlan) -> _Core:
    tables = _Tables(plan)
    source = _source(plan, tables, _required_aliases(plan))
    base = tables.tables[plan.base_alias]
    totals: dict[str, FromClause] = {}
    for metric in plan.metrics:
        if metric.related is None:
            continue
        joined = _related_totals(metric.related, metric.agg, f"related_{len(totals)}")
        totals[metric.label] = joined
        parent = base.c[metric.related.rows.parent_column]
        source = source.outerjoin(joined, joined.c.k == parent)
    conditions = _shared_where(tables, plan)

    labelled: dict[str, ColumnElement[Any]] = {}
    group_exprs: list[ColumnElement[Any]] = []
    columns: list[ColumnElement[Any]] = []
    exprs: dict[str, ColumnElement[Any]] = {}
    if plan.intent_type == "row_list":
        columns = [tables.col(f).label(f.label) for f in plan.select]
    else:
        for group in plan.group_by:
            if group.key is not None:
                key = tables.value(group.key)
                group_exprs.append(key)
                if group.key_shown:
                    columns.append(key.label(group.key.label))
                    _label(labelled, group.key.label, key)
            expr = tables.value(group.field)
            if group.grain is not None:
                expr = GRAINS[group.grain](expr)
            group_exprs.append(expr)
            columns.append(expr.label(group.label))
            _label(labelled, group.label, expr)
        samples = source
        if group_exprs and any(metric.agg in _STATISTICS for metric in plan.metrics):
            conditions += _nonblank_groups(tables, plan.group_by, group_exprs)
        # Plain metrics first, then calcs over them, then ratios, which may read a calc.
        exprs = {
            m.label: _related_total(totals[m.label], m) if m.label in totals else _metric(tables, m)
            for m in plan.metrics
            if m.agg not in _STATISTICS | {"ratio", "calc", "share"}
        }
        exprs.update({m.label: _calc(exprs, m) for m in plan.metrics if m.agg == "calc"})
        for metric in plan.metrics:
            if metric.agg in _STATISTICS:
                assert metric.field is not None
                value = tables.value(metric.field)
                if group_exprs:
                    statistic = _statistic_query(
                        samples, value, group_exprs, conditions, metric.percentile
                    )
                    source, expr = _join_statistic(source, statistic, group_exprs)
                elif metric.percentile is None or metric.percentile == 50:
                    expr = _median(source, value, conditions)
                else:
                    expr = _statistic_query(
                        source, value, [], conditions, metric.percentile
                    ).scalar_subquery()
            elif metric.agg == "ratio":
                expr = _ratio(exprs, metric)
            elif metric.agg == "share":
                expr = _share(plan, tables, exprs, metric)
            else:
                expr = exprs[metric.label]
            columns.append(expr.label(metric.label))
            _label(labelled, metric.label, expr)

    stmt = select(*columns)
    if group_exprs or not plan.metrics or any(m.agg not in _STATISTICS for m in plan.metrics):
        stmt = stmt.select_from(source).where(*conditions)
    if group_exprs:
        stmt = stmt.group_by(*group_exprs)
    return _Core(tables, stmt, labelled, group_exprs, exprs)


def _nonblank_groups(
    tables: _Tables, groups: tuple[PlanGroup, ...], expressions: list[ColumnElement[Any]]
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [expr.is_not(None) for expr in expressions]
    for group in groups:
        for field in (group.field, group.key):
            if field is not None and field.type == "text":
                conditions.append(func.trim(tables.col(field)) != literal_column("''"))
    return conditions


def _apply_having(
    stmt: Select[Any], labelled: dict[str, ColumnElement[Any]], plan: QueryPlan
) -> Select[Any]:
    if plan.having:
        stmt = stmt.having(
            and_(*[_compare(labelled[h.metric], h.op, h.values) for h in plan.having])
        )
    return stmt


def _order_summary(
    stmt: Select[Any],
    labelled: dict[str, ColumnElement[Any]],
    group_exprs: list[ColumnElement[Any]],
    plan: QueryPlan,
) -> Select[Any]:
    order = [_ordered(labelled[item.label or ""], item.direction) for item in plan.order_by]
    order += [expr.asc().nulls_last() for expr in group_exprs]
    return stmt.order_by(*order)


def _ordered(expr: ColumnElement[Any], direction: str) -> ColumnElement[Any]:
    return (expr.desc() if direction == "desc" else expr.asc()).nulls_last()


def _apply_limit(stmt: Select[Any], plan: QueryPlan, peek: bool) -> Select[Any]:
    if plan.limit is not None:
        return stmt.limit(plan.limit + int(peek))
    return stmt


def _build_rows(plan: QueryPlan, *, peek: bool = False, per_stage: bool = False) -> Select[Any]:
    core = _core(plan)
    tables, stmt, labelled, group_exprs = core.tables, core.stmt, core.labelled, core.group_exprs
    if per_stage:
        stmt = stmt.where(*_nonblank_groups(tables, plan.group_by, group_exprs))
        return _apply_having(stmt, labelled, plan)
    stmt = _apply_having(stmt, labelled, plan)
    if plan.intent_type != "row_list":
        stmt = _order_summary(stmt, labelled, group_exprs, plan)
        return _apply_limit(stmt, plan, peek)
    order: list[ColumnElement[Any]] = []
    for item in plan.order_by:
        expr = tables.value(item.field) if item.field is not None else labelled[item.label or ""]
        # Explicit NULLS LAST both ways: by default Postgres puts NULLs first when
        # descending and SQLite puts them last, so the same intent would sort differently.
        order.append(_ordered(expr, item.direction))
    # Then a defined order inside ties: every group column (its key first), or a row
    # list's key, ascending. Without it, tied rows come back in whatever order the
    # engine returns, which differs between Postgres and SQLite.
    order += [tables.value(f).asc().nulls_last() for f in plan.tiebreak]
    if order:
        stmt = stmt.order_by(*order)
    if peek and plan.limit is not None:
        for index, item in enumerate(plan.order_by):
            if item.field is not None and _hidden_order_index(plan, index):
                stmt = stmt.add_columns(tables.value(item.field).label(f"{ORDER_PREFIX}{index}"))
    return _apply_limit(stmt, plan, peek)


RANK_LABEL = "_rank"
TIE_LABEL = "_tied_within"


def _numeric_target(plan: QueryPlan, item: PlanOrder) -> bool:
    """Whether a ranking's ordering value is a number, which ties within TIE_TOLERANCE."""
    if item.field is not None:
        return item.field.type in NUMERIC_TYPES
    metric = next((m for m in plan.metrics if m.label == item.label), None)
    if metric is not None:
        temporal = metric.field is not None and metric.field.type in TEMPORAL_TYPES
        return not (metric.agg in ("min", "max") and temporal)
    group = next(g for g in plan.group_by if g.label == item.label)
    return group.grain is None and group.field.type in NUMERIC_TYPES


def _same(a: ColumnElement[Any], b: ColumnElement[Any], numeric: bool) -> ColumnElement[bool]:
    """Whether two ordering values tie, as `values_tie` decides it in Python."""
    if numeric:
        close = func.abs(cast(a, Float) - cast(b, Float)) <= literal_column(f"{TIE_TOLERANCE:f}")
    else:
        close = a == b
    return or_(and_(a.is_(None), b.is_(None)), close)


def _build_windowed(plan: QueryPlan, *, peek: bool, flag_ties: bool) -> Select[Any]:
    """Window columns (shares, a ranking) over the grouped or listed rows, then HAVING,
    the ranking's cut, ORDER BY and LIMIT outside them: a window sees every row the
    query selects, before any is filtered out. Columns the outer query needs but does
    not return are carried under names that start with "_", which no label does."""
    core = _core(plan)
    tables, labelled = core.tables, core.labelled
    extra: list[ColumnElement[Any]] = []
    grouped = plan.intent_type != "row_list"
    # A row list's defined order inside ties is its key; an entity with no key orders by
    # every selected value instead, so the same rows in any stored order rank alike (rows
    # equal on all of them show the same whichever is kept).
    row_tiebreak = plan.tiebreak or plan.select

    # Without a key, text that a case-blind collation calls equal would tie again, so
    # those values are compared byte by byte (also outside the subquery, which may not
    # keep a collation).
    binary = [not plan.tiebreak and f.type == "text" and not f.text_number for f in row_tiebreak]

    def tie_value(index: int) -> ColumnElement[Any]:
        value = tables.value(row_tiebreak[index])
        return BinaryText(value) if binary[index] else value

    key_names: dict[str, str] = {}
    for index, group in enumerate(plan.group_by):
        if group.key is not None:
            name = group.key.label if group.key_shown else f"_wk{index}"
            key_names[group.label] = name
            if not group.key_shown:
                extra.append(tables.value(group.key).label(name))
    if not grouped:
        for index, item in enumerate(plan.order_by):
            assert item.field is not None
            extra.append(tables.value(item.field).label(f"{ORDER_PREFIX}{index}"))
        extra += [tie_value(i).label(f"_wt{i}") for i in range(len(row_tiebreak))]
    rank = plan.rank
    limit_param: ColumnElement[Any] | None = None
    if rank is not None:
        limit_param = bindparam(None, rank.limit, type_=BigInteger())
        if grouped:
            partition = _within(plan, tables, rank.within)
            values = [labelled[o.label or ""] for o in rank.order_by]
            tiebreak = [e.asc().nulls_last() for e in core.group_exprs]
        else:
            partition = [tables.value(f) for f in rank.fields]
            extra += [p.label(f"_wp{i}") for i, p in enumerate(partition)]
            values = [tables.value(o.field) for o in rank.order_by if o.field is not None]
            tiebreak = [tie_value(i).asc().nulls_last() for i in range(len(row_tiebreak))]
        window_order = [
            (v.desc() if o.direction == "desc" else v.asc()).nulls_last()
            for v, o in zip(values, rank.order_by, strict=True)
        ] + tiebreak
        row_number = func.row_number().over(partition_by=partition, order_by=window_order)
        extra.append(row_number.label(RANK_LABEL))
        if flag_ties:

            def following(expr: ColumnElement[Any]) -> ColumnElement[Any]:
                return func.lead(expr).over(partition_by=partition, order_by=window_order)

            one: ColumnElement[Any] = literal_column("1", BigInteger())
            same = [
                _same(v, following(v), _numeric_target(plan, o))
                for v, o in zip(values, rank.order_by, strict=True)
            ]
            tied = and_(row_number == limit_param, following(one).is_not(None), *same)
            extra.append(
                case((tied, one), else_=literal_column("0", BigInteger())).label(TIE_LABEL)
            )

    # Inside the subquery every returned column takes a unique name (`_c<n>`): a row list
    # may select two fields with one label, which a subquery cannot hold. The outer query
    # gives each its label back.
    labels = [c.name for c in core.stmt.selected_columns]
    inner = [
        c.element.label(f"_c{i}") if isinstance(c, Label) else c.label(f"_c{i}")
        for i, c in enumerate(core.stmt.selected_columns)
    ]
    sub = core.stmt.with_only_columns(*inner, *extra).subquery("windowed")
    renamed = {label: f"_c{i}" for i, label in reversed(list(enumerate(labels)))}

    def named(label: str) -> ColumnElement[Any]:
        return sub.c[renamed.get(label, label)]

    columns: list[ColumnElement[Any]] = [
        sub.c[f"_c{i}"].label(label) for i, label in enumerate(labels)
    ]
    if peek and plan.limit is not None and not grouped:
        columns += [
            sub.c[f"{ORDER_PREFIX}{i}"]
            for i in range(len(plan.order_by))
            if _hidden_order_index(plan, i)
        ]
    if rank is not None and flag_ties:
        columns.append(sub.c[TIE_LABEL])
    stmt = select(*columns).select_from(sub)
    if rank is not None:
        assert limit_param is not None
        stmt = stmt.where(sub.c[RANK_LABEL] <= limit_param)
    if plan.having:
        stmt = stmt.where(and_(*[_compare(named(h.metric), h.op, h.values) for h in plan.having]))

    def group_order(groups: list[PlanGroup]) -> list[ColumnElement[Any]]:
        out: list[ColumnElement[Any]] = []
        for group in groups:
            if group.label in key_names:
                out.append(named(key_names[group.label]).asc().nulls_last())
            out.append(named(group.label).asc().nulls_last())
        return out

    order: list[ColumnElement[Any]] = []
    for index, item in enumerate(plan.order_by):
        expr = named(item.label or "") if grouped else sub.c[f"{ORDER_PREFIX}{index}"]
        order.append((expr.desc() if item.direction == "desc" else expr.asc()).nulls_last())
    # Then each ranking group together, its rows in rank order; then the same defined
    # order inside ties as an unranked query.
    if rank is not None:
        if grouped:
            order += group_order([g for g in plan.group_by if g.label in rank.within])
        else:
            order += [sub.c[f"_wp{i}"].asc().nulls_last() for i in range(len(rank.fields))]
        order.append(sub.c[RANK_LABEL].asc())
    if grouped:
        order += group_order(list(plan.group_by))
    else:
        for i in range(len(row_tiebreak)):
            value: ColumnElement[Any] = sub.c[f"_wt{i}"]
            order.append((BinaryText(value) if binary[i] else value).asc().nulls_last())
    stmt = stmt.order_by(*order)
    if peek and plan.limit is not None:
        stmt = stmt.limit(plan.limit + 1)
    elif plan.limit is not None:
        stmt = stmt.limit(plan.limit)
    return stmt


def dialect_for(name: str) -> Dialect:
    if name == "postgresql":
        return postgresql.psycopg.dialect()  # type: ignore[no-any-return]
    if name == "sqlite":
        return sqlite.pysqlite.dialect()  # type: ignore[no-any-return]
    raise ValueError(f"unsupported dialect {name!r}")


def compile_sql(stmt: Select[Any], dialect_name: str) -> tuple[str, dict[str, Any]]:
    """The SQL text (placeholders only) and its bound parameters."""
    compiled = stmt.compile(
        dialect=dialect_for(dialect_name), compile_kwargs={"render_postcompile": True}
    )
    return str(compiled), dict(compiled.params)
