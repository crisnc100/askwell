"""Plain-English description of a validated intent, written purely by code.

Used when two independent fills produce different rows so the user can pick the reading
they meant. Reads only the structured intent (never database rows).
"""

from __future__ import annotations

from askwell.core.intent import (
    AggregateOf,
    Computed,
    ComputedPart,
    Condition,
    DateRange,
    DaysBetween,
    FieldExpr,
    FilterGroup,
    GroupBy,
    HasFilter,
    Having,
    Intent,
    Metric,
    OrderBy,
    PerStage,
    RankWithin,
    Scalar,
    Series,
)

_AGG_WORDS: dict[str, str] = {
    "count": "count",
    "count_distinct": "count of distinct",
    "sum": "sum",
    "avg": "average",
    "min": "minimum",
    "max": "maximum",
    "median": "median",
}

_OP_WORDS: dict[str, str] = {
    "eq": "=",
    "neq": "≠",
    "gt": ">",
    "gte": "≥",
    "lt": "<",
    "lte": "≤",
}

_EXPR_SIGNS: dict[str, str] = {
    "multiply": "times",
    "subtract": "minus",
    "add": "plus",
    "divide": "divided by",
}


def _words(token: str) -> str:
    return token.replace("_", " ")


def _field_text(expr: FieldExpr) -> str:
    if isinstance(expr, str):
        return expr
    if isinstance(expr, Computed):
        sign = _EXPR_SIGNS.get(expr.op, expr.op)
        return f"{_side_text(expr.left)} {sign} {_side_text(expr.right)}"
    if isinstance(expr, DaysBetween):
        start, end = expr.days_between[0], expr.days_between[1]
        return f"days from {start} to {end}"
    return str(expr)


def _side_text(side: str | ComputedPart) -> str:
    if isinstance(side, str):
        return side
    return f"({side.left} {_EXPR_SIGNS.get(side.op, side.op)} {side.right})"


def _scalar_text(value: Scalar | AggregateOf | None) -> str:
    if isinstance(value, AggregateOf):
        return f"the {_words(value.of)}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return str(value)


def _condition_text(item: Condition | FilterGroup | HasFilter) -> str:
    if isinstance(item, FilterGroup):
        if item.any_of:
            return "either " + " or ".join(_condition_text(c) for c in item.any_of)
        if item.all_of:
            return " and ".join(_condition_text(c) for c in item.all_of)
        return ""
    if isinstance(item, HasFilter):
        verb = "has no" if item.none else "has"
        if item.where:
            where = " and ".join(_condition_text(c) for c in item.where)
            return f"{verb} {item.has} where {where}"
        return f"{verb} {item.has}"
    field = _field_text(item.field)
    if item.op in _OP_WORDS:
        target = item.other_field if item.other_field is not None else _scalar_text(item.value)
        return f"{field} {_OP_WORDS[item.op]} {target}"
    if item.op == "between" and item.values and len(item.values) == 2:
        return f"{field} between {_scalar_text(item.values[0])} and {_scalar_text(item.values[1])}"
    if item.op == "in" and item.values is not None:
        vals = ", ".join(_scalar_text(v) for v in item.values)
        return f"{field} in ({vals})"
    if item.op == "is_null":
        return f"{field} is not empty" if item.value is False else f"{field} is empty"
    if item.op == "ilike_contains":
        return f'{field} contains "{_scalar_text(item.value)}"'
    return f"{field} {item.op}"


def _metric_text(metric: Metric, source: str) -> str:
    if metric.agg == "ratio":
        pct = " (%)" if metric.as_percent else ""
        base = f"ratio {metric.numerator} ÷ {metric.denominator}{pct}"
        return f"{metric.alias}: {base}" if metric.alias else base
    if metric.agg == "calc":
        sign = _EXPR_SIGNS.get(metric.op or "", metric.op or "")
        base = f"{metric.left} {sign} {metric.right}"
        return f"{metric.alias}: {base}" if metric.alias else base
    if metric.agg == "share":
        within = " and ".join(metric.within or [])
        total = f"its total within the same {within}" if within else "the total of all rows"
        pct = " (%)" if metric.as_percent else ""
        base = f"share: {metric.of} ÷ {total}{pct}"
        return f"{metric.alias} ({base})" if metric.alias else base
    if metric.related is not None:
        word = _AGG_WORDS.get(metric.agg, metric.agg)
        target = metric.related
        if metric.field is not None:
            target = f"{_field_text(metric.field)} over {metric.related}"
        what = f"{word} of {target} per {source} row, 0 when none"
        if metric.where:
            conds = " and ".join(_condition_text(c) for c in metric.where)
            what = f"{what}, only {metric.related} where {conds}"
        return f"{metric.alias} ({what})" if metric.alias else what
    if metric.agg == "count_distinct":
        what = f"count of distinct {_field_text(metric.field) if metric.field else source}"
    else:
        word = _AGG_WORDS.get(metric.agg, metric.agg)
        if metric.agg == "percentile" and metric.percentile is not None:
            word = f"percentile {str(metric.percentile).removesuffix('.0')}"
        distinct = "distinct " if metric.distinct else ""
        target = _field_text(metric.field) if metric.field is not None else source
        what = f"{word} of {distinct}{target}"
    if metric.where:
        conds = " and ".join(_condition_text(c) for c in metric.where)
        what = f"{what} where {conds}"
    return f"{metric.alias} ({what})" if metric.alias else what


def _date_range_text(dr: DateRange) -> str:
    prefix = f"{dr.field}: " if dr.field else ""
    if dr.relative:
        span = _words(dr.relative)
        if dr.n is not None:
            span = span.replace(" n ", f" {dr.n} ")
        return prefix + span
    return f"{prefix}from {dr.start} to before {dr.end}"


def _group_text(group: GroupBy) -> str:
    if group.grain:
        return f"{group.field} by {_words(group.grain)}"
    return group.field


def _having_text(rule: Having) -> str:
    if rule.op == "between" and rule.values and len(rule.values) == 2:
        return f"{rule.metric} between {rule.values[0]:g} and {rule.values[1]:g}"
    op = _OP_WORDS.get(rule.op, rule.op)
    val = f"{rule.value:g}" if rule.value is not None else ""
    return f"{rule.metric} {op} {val}".strip()


def _order_text(order: OrderBy) -> str:
    direction = "high to low" if order.direction == "desc" else "low to high"
    return f"{order.target} ({direction})"


def _rank_text(rank: RankWithin) -> str:
    within = " and ".join(rank.within)
    order = ", ".join(_order_text(o) for o in rank.order_by)
    return f"keeping the first {rank.limit} per {within} by {order}"


def _series_text(item: Series) -> str:
    what = _metric_text(item.metric, "rows")
    prefix = f"{item.alias}: " if item.alias else ""
    if item.where:
        conds = " and ".join(_condition_text(c) for c in item.where)
        return f"{prefix}{what} by {item.date_field} where {conds}"
    return f"{prefix}{what} by {item.date_field}"


def _per_text(per: PerStage, entity: str) -> str:
    groups = ", ".join(_group_text(g) for g in per.group_by)
    metrics = ", ".join(_metric_text(m, entity) for m in per.metrics)
    text = f"per {groups}: {metrics}"
    if per.having:
        text += ", keeping groups where " + " and ".join(_having_text(h) for h in per.having)
    return text


def describe_intent(intent: Intent) -> str:
    """Turn a validated intent into one plain-English sentence describing what it computes."""
    if intent.intent_type == "unanswerable":
        return intent.unanswerable_reason or "Cannot answer"

    entity = intent.entity or "rows"
    parts: list[str] = []

    if intent.intent_type == "date_series":
        grain = _words(intent.grain) if intent.grain else "period"
        series = "; ".join(_series_text(s) for s in intent.series)
        parts.append(f"Per {grain} on {entity}: {series}")
    elif intent.intent_type == "row_list":
        cols = ", ".join(_field_text(f) for f in intent.select)
        parts.append(f"List {cols} from {entity}")
    elif intent.per is not None:
        outer = ", ".join(_metric_text(m, "those groups") for m in intent.metrics)
        parts.append(f"{outer}, from {entity} ({_per_text(intent.per, entity)})")
    else:
        metrics = ", ".join(_metric_text(m, entity) for m in intent.metrics)
        parts.append(f"{metrics} on {entity}")

    if intent.filters:
        parts.append("where " + " and ".join(_condition_text(f) for f in intent.filters))
    if intent.date_range is not None:
        parts.append(_date_range_text(intent.date_range))
    if intent.group_by:
        parts.append("grouped by " + ", ".join(_group_text(g) for g in intent.group_by))
    if intent.having:
        parts.append("keeping groups where " + " and ".join(_having_text(h) for h in intent.having))
    if intent.rank_within is not None:
        parts.append(_rank_text(intent.rank_within))
    if intent.order_by:
        parts.append("sorted by " + ", ".join(_order_text(o) for o in intent.order_by))
    if intent.limit is not None:
        parts.append(f"limit {intent.limit}")

    sentence = ", ".join(parts)
    return sentence[0].upper() + sentence[1:] if sentence else sentence
