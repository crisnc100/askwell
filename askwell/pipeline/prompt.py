"""The interpret prompt: instructions plus a compact registry view.

The view lists entities, fields and relationships in registry order. Hidden fields are
never in it. When it is over budget, truncation is deterministic: allowed values past 20
per field go first, then descriptions shorten (60 characters, then none). Every step
taken is returned so the caller can log it.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from askwell.core.features import ALL, Features
from askwell.core.registry import FieldDef, Registry, enabled_links, link_shown
from askwell.core.validate import Issue
from askwell.llm.types import ChatMessage

PROMPT_VERSION = "interpret-v4"
MAX_VALUES = 20
SHORT_DESCRIPTION = 60

# Worked examples on a made-up schema (tickets and agents), so the prompt teaches the
# grammar without naming any real schema's tables. Each example requires every feature it uses.
EXAMPLES: list[tuple[tuple[str, ...], str, dict[str, Any]]] = [
    (
        (),
        "What percentage of tickets were escalated?",
        {
            "intent_type": "summary",
            "entity": "tickets",
            "metrics": [
                {
                    "agg": "count",
                    "alias": "escalated",
                    "where": [{"field": "stage", "op": "eq", "value": "escalated"}],
                },
                {"agg": "count", "alias": "total"},
                {
                    "agg": "ratio",
                    "alias": "pct_escalated",
                    "numerator": "escalated",
                    "denominator": "total",
                    "as_percent": True,
                },
            ],
        },
    ),
    (
        (),
        "Tickets opened and tickets closed per week this quarter",
        {
            "intent_type": "date_series",
            "entity": "tickets",
            "grain": "iso_week",
            "date_range": {"relative": "this_quarter"},
            "series": [
                {"metric": {"agg": "count"}, "date_field": "opened_on", "alias": "opened"},
                {"metric": {"agg": "count"}, "date_field": "closed_on", "alias": "closed"},
            ],
        },
    ),
    (
        ("durations",),
        "Mean days from a ticket being opened to it being closed, by stage?",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "metrics": [
                {
                    "agg": "avg",
                    "alias": "avg_days",
                    "field": {"days_between": ["opened_on", "closed_on"]},
                }
            ],
            "group_by": [{"field": "stage"}],
        },
    ),
    (
        ("computed",),
        "What did each team bill, minutes times the agent's rate?",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "metrics": [
                {
                    "agg": "sum",
                    "alias": "billed",
                    "field": {"op": "multiply", "left": "minutes", "right": "agents.rate"},
                }
            ],
            "group_by": [{"field": "agents.team"}],
        },
    ),
    (
        ("has",),
        "Which agents have no escalated tickets?",
        {
            "intent_type": "row_list",
            "entity": "agents",
            "select": ["id", "team"],
            "filters": [
                {
                    "has": "tickets",
                    "none": True,
                    "where": [{"field": "stage", "op": "eq", "value": "escalated"}],
                }
            ],
        },
    ),
    (
        ("vs_aggregate",),
        "Tickets opened this month that took longer than this month's average",
        {
            "intent_type": "row_list",
            "entity": "tickets",
            "select": ["id", "minutes"],
            "filters": [{"field": "minutes", "op": "gt", "value": {"of": "avg"}}],
            "date_range": {"field": "opened_on", "relative": "this_month"},
        },
    ),
    (
        ("two_step", "median"),
        "What is the median of each agent's total minutes on closed tickets?",
        {
            "intent_type": "summary",
            "entity": "tickets",
            "filters": [{"field": "stage", "op": "eq", "value": "closed"}],
            "per": {
                "group_by": [{"field": "agent_id"}],
                "metrics": [{"agg": "sum", "field": "minutes", "alias": "agent_minutes"}],
            },
            "metrics": [{"agg": "median", "field": "agent_minutes", "alias": "median_minutes"}],
        },
    ),
    (
        ("two_step",),
        "Average minutes per ticket, by team",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "metrics": [{"agg": "avg", "field": "minutes", "alias": "avg_minutes"}],
            "group_by": [{"field": "agents.team"}],
        },
    ),
    (
        (),
        "Per agent, count the months that had at least one ticket they closed.",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs a distinct count of months, which the intent "
            "cannot express",
        },
    ),
]

_BEFORE_FEATURES = """\
You turn a business question about one database into a structured intent (JSON). You \
never write SQL. Code validates your intent against the registry below and writes the \
query, so use only the entities and fields listed, by their exact names.

How to fill the intent:
- intent_type: "summary" (one row of metrics), "grouped_summary" (metrics per group_by), \
"row_list" (rows of `select` fields), "date_series" (one row per calendar period, one \
column per series), or "unanswerable".
- entity: the base table. Fields on other entities are written "entity.field" and are \
joined for you along the relationships listed; a bare "field" means the base entity.
- metrics: {"agg": count|count_distinct|sum|avg|min|max, "field": ..., "alias": ...}. \
count without a field counts rows. Aliases are lowercase slugs, distinct from group \
labels.
- A metric may have its own "where": [conditions] (same form as filters, no groups). It \
then counts or sums only the rows that match, while other metrics still see every row. \
Use it for "how many of them are X" next to a total.
- A ratio metric divides one metric by another of the same intent: {"agg": "ratio", \
"alias", "numerator": <metric alias>, "denominator": <metric alias>, "as_percent": \
true|false}. Both parts are plain metrics (not ratios). as_percent multiplies by 100. \
Use it for shares, percentages, rates and averages per item. A ratio can be sorted on \
and used in having.
- filters: a list combined with AND. Each item is a condition {"field", "op", ...} or one \
group {"any_of": [conditions]} / {"all_of": [conditions]} (groups do not nest). \
Operators: eq, neq, gt, gte, lt, lte take "value" (or "other_field" to compare two \
fields); between takes "values": [low, high]; in takes "values": [...]; is_null takes \
"value": true (IS NULL) or false (IS NOT NULL); ilike_contains takes a text "value". \
Categorical fields list their allowed values: use one of them. Never add a filter the \
question does not state.
- date_range: {"field": <a date field>, "relative": <token>} with tokens today, \
yesterday, last_n_days, last_n_weeks, last_n_months (these three need "n"), this_week, \
last_week, this_month, last_month, this_quarter, last_quarter, this_year, ytd, \
last_year; or {"field", "start", "end"} as ISO dates, end exclusive. A named span of \
whole months ("in March", "from March to May") takes "start" and "end": the first day \
of its first month and the first day after its last month. Do not compute dates for \
the relative tokens and do not also filter that field.
- group_by: [{"field", "grain"}]; grain (day, iso_week, month, quarter, year) only on \
date fields. A grouped label is the field name (or "entity__field" for joined fields), \
plus "_<grain>" when a grain is set.
- having: [{"metric": <metric alias>, "op", "value" or "values"}], only with group_by.
- order_by: [{"target": <metric alias, group label or field>, "direction": asc|desc}]; \
limit: a positive integer.
- date_series: for two or more things counted by different dates in one table (for \
example, created per month next to finished per month). It takes "entity", "grain", \
optional "filters" shared by every series, an optional "date_range" with no "field" \
(it applies to each series by its own date), and "series": 1 to 4 items of \
{"metric": {"agg", "field"}, "date_field": <a date field>, "where": [conditions], \
"alias"}. The first column is "period". No metrics, select, group_by, having, order_by \
or limit.
"""

# What each switchable feature adds to "How to fill the intent", and what the prompt
# says is out of reach when it is switched off.
_FEATURE_TEXT: dict[str, tuple[str, str]] = {
    "computed": (
        """\
- A value computed from two numeric fields, row by row: {"op": "multiply"|"subtract"|\
"add", "left": <field>, "right": <field>, "alias"}. It goes wherever a field goes in \
metrics, select and filters (quantity times price, price minus cost). Exactly two \
fields; it does not nest. A selected one is sorted by its alias.
""",
        "a product of two fields (such as quantity times price)",
    ),
    "durations": (
        """\
- Days between two dates, with fractions: {"days_between": [<date field>, <date field \
or "now">], "alias"}; "now" is the reference date. It goes wherever a numeric field \
goes (average days to close, how long each item has been open).
""",
        "a duration between two dates",
    ),
    "has": (
        """\
- A related-rows filter, in filters: {"has": <entity>, "where": [conditions], "none": \
true|false}. It keeps the base rows that have (with "none": true, that have no) rows of \
that entity leading to them, directly or along a chain of links. "where" narrows which \
related rows count; its fields are read from that entity.
""",
        '"has none" questions (items with no related rows)',
    ),
    "vs_aggregate": (
        """\
- To compare a numeric field of the base entity with its own average, minimum or \
maximum: {"field", "op": eq|neq|gt|gte|lt|lte, "value": {"of": "avg"|"min"|"max"}}, as \
a top-level filter of a summary or row_list. The aggregate is taken over the rows the \
question selects (its other filters and date range, which must all be on the base \
entity). When the question compares with a different set of rows ("this year's jobs \
longer than last year's average"), it is unanswerable.
""",
        "comparison with an average or other aggregate",
    ),
    "two_step": (
        """\
- Use "per": {"group_by", "metrics", "having"} in a summary when the question first \
computes one result per group, then aggregates those groups. Filters and date_range \
apply to the source rows. If several rows make up one item and the requested statistic \
is over whole items, compute each item's value from its rows first. Do not substitute \
a statistic over the individual rows. Rows with blank group keys are excluded. Give each per \
metric an alias. Put conditions on group totals or counts in per.having (for example, \
keep groups where a count_distinct alias is greater than 1). Outer metrics may count \
groups (count without a field) or aggregate a numeric per metric by its alias (sum, \
avg, min, max, or median if available). Outer metrics take no distinct, where, or \
ratio. No nesting per or using outer group_by, having, order_by or limit. A question \
that says "per" but only needs an aggregate of source rows still uses the ordinary \
summary or grouped_summary.\n""",
        "aggregating in two steps over groups",
    ),
    "median": (
        """\
- Use {"agg": "median", "field": <numeric field or expression>} in a summary. With \
per, use the alias of a numeric per metric as the field. Median gives one value for \
the whole set, so refuse median by a group or calendar period. No median inside per \
or a ratio, and no distinct or metric-level where on a median. If a question asks \
for median and an unsupported statistic, such as the 90th percentile, refuse the \
whole question.\n""",
        "median",
    ),
}

_ALWAYS_OUT = (
    "set operations (in both of two lists, in one but not the other), comparison with the "
    "top row's value, a distinct count of periods, and window functions (running totals, "
    "ranks within groups), percentiles other than the median, and aggregation deeper than two steps"
)


# The has text when links can be named; with link_roles off the validator refuses
# `entity@link`, so the prompt does not teach it.
_HAS_NAMED_LINK = _FEATURE_TEXT["has"][0].replace(
    "that entity.\n", 'that entity. When two links lead back, name one as "entity@link".\n'
)


def system_prompt(features: Features = ALL) -> str:
    """The instructions, describing each switched-on feature and naming every other one
    as out of reach."""
    described = "".join(
        _HAS_NAMED_LINK if name == "has" and "link_roles" in features else text
        for name, (text, _) in _FEATURE_TEXT.items()
        if name in features
    )
    off = [out for name, (_, out) in _FEATURE_TEXT.items() if name not in features]
    out_of_reach = ", ".join([*off, _ALWAYS_OUT])
    examples = "".join(
        f"Q: {q}\nA: {json.dumps(intent)}\n"
        for required, q, intent in EXAMPLES
        if features.issuperset(required)
    )
    return (
        _BEFORE_FEATURES
        + described
        + """\
- unanswerable_reason: only for "unanswerable", and it must say what is missing. Leave \
it out of every other intent.

Refuse first. When a question needs something this intent cannot express, answer \
"unanswerable" and name what is missing, rather than answer a nearby question. Still \
out of reach: """
        + out_of_reach
        + """\
. Also answer "unanswerable" when the data is not in the registry, when the question \
needs a field that is not listed (some fields are deliberately hidden), or when it asks \
to change data (insert, update, delete, drop). Never guess a field or a value that is \
not listed.

Examples, on a made-up schema (tickets with opened_on, closed_on, stage and minutes; \
agents with team and rate; tickets.agent_id links to agents.id):
"""
        + examples
    )


SYSTEM_PROMPT = system_prompt(ALL)


@dataclass
class PromptView:
    text: str
    truncation: list[str] = field(default_factory=list[str])
    # The switches the view was rendered for; the instructions describe the same ones.
    features: Features = ALL


def _field_line(name: str, fdef: FieldDef, max_values: int | None, desc_len: int | None) -> str:
    parts = [f"- {name}: {fdef.type}"]
    if fdef.aggregatable:
        parts.append(" (measure)")
    if not fdef.filterable:
        parts.append(" (not filterable)")
    if fdef.categorical and fdef.allowed_values:
        values = fdef.allowed_values
        shown = values if max_values is None else values[:max_values]
        more = f", … +{len(values) - len(shown)} more" if len(shown) < len(values) else ""
        parts.append(f", one of [{', '.join(shown)}{more}]")
    if fdef.aliases:
        parts.append(f"; aliases: {', '.join(fdef.aliases)}")
    description = fdef.description
    if desc_len is not None:
        description = description[:desc_len].rstrip() + ("…" if len(description) > desc_len else "")
    if description:
        parts.append(f" — {description}")
    return "".join(parts)


def _render(
    registry: Registry,
    now: datetime,
    max_values: int | None,
    desc_len: int | None,
    time_zone: str,
    features: Features = ALL,
) -> str:
    registry = enabled_links(registry, features)
    lines = [f"Reference date: {now.date().isoformat()} ({time_zone}).", "", "Entities:"]
    for slug, entity in registry.entities.items():
        header = f"## {slug}"
        if entity.aliases:
            header += f" (aliases: {', '.join(entity.aliases)})"
        description = entity.description
        if desc_len is not None:
            description = description[:desc_len]
        if description:
            header += f" — {description}"
        lines.append(header)
        for name, fdef in entity.fields.items():
            if fdef.hidden:
                continue
            lines.append(_field_line(name, fdef, max_values, desc_len))
    # A relationship whose key field is hidden is left out: listing it would name the
    # hidden field. (The validator still uses it for joins.)
    shown = [rel for rel in registry.relationships if link_shown(registry, rel)]
    if shown:
        lines += ["", "Relationships (many-to-one; joins follow them):"]
        for rel in shown:
            lines.append(f"- {rel.from_entity}.{rel.from_field} -> {rel.to_entity}.{rel.to_field}")
    pairs = Counter((rel.from_entity, rel.to_entity) for rel in shown)
    doubled = [rel for rel in shown if pairs[(rel.from_entity, rel.to_entity)] > 1]
    # Written only for a schema that has such links, so every other prompt is unchanged.
    if doubled and "link_roles" in features:
        lines += [
            "",
            "Named links: these entities are linked in more than one way. A field across one "
            "of them names the link, as entity@link.field, where link is the linking field:",
        ]
        for rel in doubled:
            lines.append(
                f"- {rel.to_entity}@{rel.from_field}.<field>: through "
                f"{rel.from_entity}.{rel.from_field}"
            )
    return "\n".join(lines) + "\n"


def registry_view(
    registry: Registry,
    now: datetime,
    budget_chars: int,
    time_zone: str = "UTC",
    features: Features = ALL,
) -> PromptView:
    """The registry part of the interpret prompt. The Confirm page's preview calls this
    same function, so it shows exactly what the model is sent."""
    steps: list[tuple[str, int | None, int | None]] = [
        ("full", None, None),
        (f"allowed values cut to {MAX_VALUES} per field", MAX_VALUES, None),
        (f"descriptions cut to {SHORT_DESCRIPTION} characters", MAX_VALUES, SHORT_DESCRIPTION),
        ("descriptions removed", MAX_VALUES, 0),
    ]
    truncation: list[str] = []
    text = ""
    for label, max_values, desc_len in steps:
        text = _render(registry, now, max_values, desc_len, time_zone, features)
        if label != "full":
            truncation.append(label)
        if len(text) <= budget_chars:
            return PromptView(text, truncation, features)
    truncation.append(f"still over budget ({len(text)} > {budget_chars} characters)")
    return PromptView(text, truncation, features)


def system_message(view: PromptView) -> str:
    return f"{system_prompt(view.features)}\n{view.text}"


def first_messages(view: PromptView, question: str) -> list[ChatMessage]:
    return [
        ChatMessage(role="system", content=system_message(view)),
        ChatMessage(role="user", content=question),
    ]


def retry_messages(
    previous: list[ChatMessage], answer: str, issues: list[Issue], parse_error: str | None
) -> list[ChatMessage]:
    if parse_error is not None:
        feedback = f"Your answer was not a valid intent: {parse_error}"
    else:
        listed = "\n".join(f"- {i.code} at {i.location}: {i.message}" for i in issues)
        feedback = f"Your intent failed validation:\n{listed}"
    return [
        *previous,
        ChatMessage(role="assistant", content=answer),
        ChatMessage(
            role="user",
            content=f"{feedback}\nReturn a corrected intent, or unanswerable with a reason.",
        ),
    ]


# The second pass (feature `second_pass`): asked only after the first pass refused. It
# describes everything interpret-v4 does, plus the slots of the full form. Its examples
# are interpret-v4's (with agents returned by name, which the second pass's made-up
# schema gives them), then one per new slot and one refusal at each new slot's edge.
SECOND_PROMPT_VERSION = "interpret-second-v3"

# interpret-v4's examples that return an agent, as the second prompt shows them: by its
# name rather than its id, so a grouped or listed item reads as the thing it is.
_BY_NAME: dict[str, dict[str, Any]] = {
    "Which agents have no escalated tickets?": {
        "intent_type": "row_list",
        "entity": "agents",
        "select": ["name", "team"],
        "filters": [
            {
                "has": "tickets",
                "none": True,
                "where": [{"field": "stage", "op": "eq", "value": "escalated"}],
            }
        ],
    },
}

SECOND_EXAMPLES: list[tuple[tuple[str, ...], str, dict[str, Any]]] = [
    (
        ("keep_zero",),
        "Escalated tickets for every agent, showing zero for agents without any",
        {
            "intent_type": "grouped_summary",
            "entity": "agents",
            "group_by": [{"field": "name"}],
            "metrics": [
                {
                    "agg": "count",
                    "related": "tickets",
                    "where": [{"field": "stage", "op": "eq", "value": "escalated"}],
                    "alias": "escalated",
                }
            ],
            "order_by": [{"target": "escalated", "direction": "desc"}],
        },
    ),
    (
        ("keep_zero",),
        "For every agent, how many different stages their tickets reached, zero if none?",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs a distinct count of related values; a related "
            "total only counts or sums rows",
        },
    ),
    (
        ("metric_math",),
        "Per team, minutes on closed tickets minus minutes on escalated ones",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "group_by": [{"field": "agents.team"}],
            "metrics": [
                {
                    "agg": "sum",
                    "field": "minutes",
                    "where": [{"field": "stage", "op": "eq", "value": "closed"}],
                    "alias": "closed_minutes",
                },
                {
                    "agg": "sum",
                    "field": "minutes",
                    "where": [{"field": "stage", "op": "eq", "value": "escalated"}],
                    "alias": "escalated_minutes",
                },
                {
                    "agg": "calc",
                    "op": "subtract",
                    "left": "closed_minutes",
                    "right": "escalated_minutes",
                    "alias": "gap",
                },
            ],
            "order_by": [{"target": "gap", "direction": "desc"}],
        },
    ),
    (
        ("metric_math",),
        "How did each team's minutes move from one week to the week after?",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs each period compared with the period before it, "
            "which the intent cannot express",
        },
    ),
    (
        ("computed", "computed3"),
        "Margin billed per team: minutes times the agent's rate less their cost rate",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "group_by": [{"field": "agents.team"}],
            "metrics": [
                {
                    "agg": "sum",
                    "alias": "margin",
                    "field": {
                        "op": "multiply",
                        "left": "minutes",
                        "right": {
                            "op": "subtract",
                            "left": "agents.rate",
                            "right": "agents.cost_rate",
                        },
                    },
                }
            ],
        },
    ),
    (
        ("computed", "computed3"),
        "Per team, the sum of (rate plus cost rate) times (minutes minus days to close)",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs a value computed from four values; a computed "
            "value takes at most three fields",
        },
    ),
    (
        ("share",),
        "What part of its team's minutes did each agent log?",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "group_by": [{"field": "agents.team"}, {"field": "agents.name"}],
            "metrics": [
                {"agg": "sum", "field": "minutes", "alias": "minutes"},
                {"agg": "share", "of": "minutes", "within": ["agents.team"], "alias": "team_part"},
            ],
        },
    ),
    (
        ("share",),
        "Each agent's mean ticket minutes as a fraction of the team's mean",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "a share divides a count or a sum by its group's total; an "
            "average has no total to divide by",
        },
    ),
    (
        ("rank_within",),
        "The two agents with the most closed tickets on each team",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "filters": [{"field": "stage", "op": "eq", "value": "closed"}],
            "group_by": [{"field": "agents.team"}, {"field": "agents.name"}],
            "metrics": [{"agg": "count", "alias": "closed"}],
            "rank_within": {
                "within": ["agents.team"],
                "order_by": [{"target": "closed", "direction": "desc"}],
                "limit": 2,
            },
        },
    ),
    (
        ("rank_within",),
        "How many minutes behind its team's busiest agent is each agent?",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs each row compared with the top row of its group, "
            "which the intent cannot express",
        },
    ),
    (
        ("grouped_stats",),
        "For each ticket stage, show the 20th and 80th percentiles of minutes spent",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "group_by": [{"field": "stage"}],
            "metrics": [
                {"agg": "percentile", "field": "minutes", "percentile": 20, "alias": "p20"},
                {"agg": "percentile", "field": "minutes", "percentile": 80, "alias": "p80"},
            ],
        },
    ),
    (
        ("grouped_stats", "two_step"),
        "Take the 80th percentile of the 20th-percentile ticket times from each agent",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs a percentile of percentiles; "
            "per cannot compute a percentile",
        },
    ),
    (
        ("per_group", "two_step"),
        "For every team, average the total ticket minutes recorded by each agent",
        {
            "intent_type": "grouped_summary",
            "entity": "tickets",
            "per": {
                "group_by": [{"field": "agents.name"}],
                "metrics": [{"agg": "sum", "field": "minutes", "alias": "agent_minutes"}],
            },
            "group_by": [{"field": "agents.team"}],
            "metrics": [{"agg": "avg", "field": "agent_minutes", "alias": "avg_agent_minutes"}],
        },
    ),
    (
        ("per_group", "two_step"),
        "Add up all minutes for each agent, then average those totals by ticket stage",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "ticket stage can vary within one agent's tickets, "
            "so an agent's total does not belong to a single stage",
        },
    ),
    (
        ("per_group", "two_step"),
        "Total minutes for each agent and month, take each agent's largest monthly total, "
        "then average those results for each team",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs three levels of grouping; "
            "per cannot contain another per",
        },
    ),
    (
        ("per_group", "two_step"),
        "Keep the five agents with the most ticket minutes, then average their totals by team",
        {
            "intent_type": "unanswerable",
            "unanswerable_reason": "it needs ordering and a limit inside per "
            "before the team averages",
        },
    ),
]

_SECOND_TEXT: dict[str, tuple[str, str]] = {
    "keep_zero": (
        """\
- A related total, in metrics: {"agg": "count"|"sum", "related": <entity>, "field", \
"where": [conditions], "alias"}. For each row of the base entity it counts (or sums \
"field" of) the rows of that entity that lead to it, directly or along a chain of \
links; a base row with none gets 0 and is kept. "field" and "where" are read from that \
entity. Use it when every item must be listed even with nothing related ("including \
those with none", "zero if none"): the base entity is the item, grouped by its key or label. \
It can be sorted on and used in having, a calc or a ratio. Only count and sum, and not \
inside per.
""",
        "totals of related rows that keep items with none",
    ),
    "metric_math": (
        """\
- A calc metric combines two other metrics of the same intent: {"agg": "calc", "op": \
"add"|"subtract"|"multiply"|"divide", "left": <metric alias>, "right": <metric alias>, \
"alias"}. Both parts are plain metrics (not a ratio or another calc); dividing by 0 \
gives an empty value. Use it for a difference between two filtered metrics (one \
period's total minus another's: two metrics with their own "where", then a calc). A \
ratio may divide a calc by a metric, for a change as a fraction or percent of the \
earlier value. A calc can be sorted on and used in having.
""",
        "arithmetic between two metrics (one total minus another)",
    ),
    "share": (
        """\
- A share metric divides a count or sum of each group by its total over a larger group: \
{"agg": "share", "of": <metric alias>, "within": [<group_by fields>], "as_percent": \
true|false, "alias"}. "within" names the group_by fields of the larger group, never all \
of them; [] takes the total over every group. It is a fraction (as_percent multiplies \
by 100), and a total of 0 gives an empty value. Use it for each item's part, share or \
fraction of its group's total. Only of a count or sum (not distinct). The total covers \
every group the filters keep, before having. It can be sorted on and used in having, \
not in a calc or a ratio.
""",
        "a share of a larger group's total",
    ),
    "rank_within": (
        """\
- To keep the first rows of each group: "rank_within": {"within": [<fields>], \
"order_by": [{"target", "direction"}], "limit": <n>}. In a grouped_summary, "within" \
names some of its group_by fields (not all), and order_by its metric aliases (not a \
share) or its other group_by fields; in a row_list, both name fields. Use it for the top \
or latest few items in each group. Rows that tie at a group's cut are cut in a fixed \
order and the answer says so. Not with having. A top-level order_by and limit then \
apply to the rows it keeps.
""",
        "top rows within each group",
    ),
    "grouped_stats": (
        """\
- A percentile takes {"agg": "percentile", "field": <numeric field or expression>, \
"percentile": <number strictly between 0 and 100>, "alias"}. Use a separate metric for \
each requested percentile, with a separate alias. Use it in summary, grouped_summary, \
or as a date_series metric; in an outer per metric use a numeric per alias as the field. \
Blank group keys are excluded and null sample values are skipped. No percentile inside \
per or in a ratio or calc, and no distinct or metric-level where on a percentile.
""",
        "percentiles other than the median, or median by group or period",
    ),
    "per_group": (
        """\
- Use grouped_summary with per to aggregate the per groups by a second set of fields. \
Every outer group_by field must have one fixed value within each per group, for example \
a field on the entity keyed by per.group_by. Refuse a field that can vary within the \
per group. Blank keys at either level are excluded. Outer having, order_by and limit \
apply after outer grouping. Do not put per, order_by or limit inside per, or use \
rank_within with per.
""",
        "grouping the results of per",
    ),
}

_TWO_FIELDS = "Exactly two fields; it does not nest."
_THREE_FIELDS = (
    "One side may itself be a value computed from two fields, for three fields in all: "
    '{"op": "multiply", "left": <field>, "right": {"op": "subtract", "left": <field>, '
    '"right": <field>}}. At most one side is computed, and it does not nest further.'
)
_SECOND_OUT = {"computed3": "a value computed from more than two fields"}
# With rank_within on, ranks within groups are no longer out of reach.
_RANKS_OUT = "window functions (running totals, ranks within groups)"
_RANKS_IN = "running totals"


_PERCENTILES_OUT = ", percentiles other than the median"
_GROUPED_PER = "per_group", "two_step"


def second_system_prompt(features: Features = ALL) -> str:
    """The second pass's instructions: interpret-v4's, with the full form's slots that
    are switched on described and the rest named as out of reach."""
    described = ""
    grouped_per = features.issuperset(_GROUPED_PER)
    for name, (text, _) in _FEATURE_TEXT.items():
        if name not in features:
            continue
        if name == "has" and "link_roles" in features:
            text = _HAS_NAMED_LINK
        if name == "computed" and "computed3" in features:
            text = text.replace(_TWO_FIELDS, _THREE_FIELDS)
        if name == "two_step" and grouped_per:
            text = text.replace("in a summary when", "in a summary or grouped_summary when")
            text = text.replace(
                "No nesting per or using outer group_by, having, order_by or limit.",
                "No nesting per. A summary with per takes no having, order_by or limit.",
            )
        if name == "two_step" and "grouped_stats" in features:
            text = text.replace("or median if available", "median or percentile if available")
        if name == "median" and "grouped_stats" in features:
            text = """\
- Use {"agg": "median", "field": <numeric field or expression>} in a summary, grouped_summary, \
or as a date_series metric. With per, use the alias of a numeric per metric as the field. \
Median skips nulls and, by group, excludes blank group keys. No median inside per or \
in a ratio or calc, and no distinct or metric-level where on a median.
"""
        described += text
    for name, (text, _) in _SECOND_TEXT.items():
        if name not in features or (name == "per_group" and not grouped_per):
            continue
        if name == "keep_zero" and "link_roles" in features:
            text = text.replace(
                "that entity.", 'that entity. When two links lead back, name one as "entity@link".'
            )
        if name == "grouped_stats" and "two_step" not in features:
            text = text.replace("; in an outer per metric use a numeric per alias as the field", "")
        described += text
    off = [out for name, (_, out) in _FEATURE_TEXT.items() if name not in features]
    off += [
        out
        for name, (_, out) in _SECOND_TEXT.items()
        if name not in features or (name == "per_group" and not grouped_per)
    ]
    off += [out for name, out in _SECOND_OUT.items() if name not in features]
    always = _ALWAYS_OUT
    if "rank_within" in features:
        always = always.replace(_RANKS_OUT, _RANKS_IN)
    always = always.replace(_PERCENTILES_OUT, "")
    out_of_reach = ", ".join([*off, always])
    examples = "".join(
        f"Q: {q}\nA: {json.dumps(_BY_NAME.get(q, intent))}\n"
        for required, q, intent in [*EXAMPLES, *SECOND_EXAMPLES]
        if features.issuperset(required)
    )
    return (
        _BEFORE_FEATURES
        + described
        + """\
- unanswerable_reason: only for "unanswerable", and it must say what is missing. Leave \
it out of every other intent.

Refuse first. When a question needs something this intent cannot express, answer \
"unanswerable" and name what is missing, rather than answer a nearby question. Still \
out of reach: """
        + out_of_reach
        + """\
. Also answer "unanswerable" when the data is not in the registry, when the question \
needs a field that is not listed (some fields are deliberately hidden), or when it asks \
to change data (insert, update, delete, drop). Never guess a field or a value that is \
not listed.

Examples, on a made-up schema (tickets with opened_on, closed_on, stage and minutes; \
agents with name, team, rate and cost_rate; tickets.agent_id links to agents.id):
"""
        + examples
    )


def second_messages(view: PromptView, question: str) -> list[ChatMessage]:
    return [
        ChatMessage(role="system", content=f"{second_system_prompt(view.features)}\n{view.text}"),
        ChatMessage(role="user", content=question),
    ]
