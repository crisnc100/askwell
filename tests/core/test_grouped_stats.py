from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine, text

from askwell.core.executor import run
from askwell.core.features import ALL
from askwell.core.intent import Intent
from askwell.core.registry import Registry
from askwell.core.sqlbuild import build
from askwell.core.validate import QueryPlan, validate
from tests.core.conftest import NOW
from tests.core.dual import pg_db, sqlite_db

STATEMENTS = [
    "CREATE TABLE teams (id INTEGER PRIMARY KEY, name TEXT, region TEXT)",
    "INSERT INTO teams VALUES (1, 'Twin', 'west'), (2, 'Twin', 'west'), (3, 'Solo', 'east'), "
    "(4, 'Null samples', 'north'), (5, 'Blank region', '  '), (6, 'No samples', 'south'), "
    "(7, 'Null region', NULL)",
    "CREATE TABLE samples (id INTEGER PRIMARY KEY, team_id INTEGER, value INTEGER, "
    "recorded_on DATE, accepted BOOLEAN)",
    "INSERT INTO samples VALUES (1, 1, 4, '2026-01-01', true), (2, 1, 8, '2026-01-02', true), "
    "(3, 2, 12, '2026-01-02', true), (4, 2, 20, '2026-01-02', true), "
    "(5, 2, NULL, '2026-01-02', true), (6, 3, 90, '2026-01-02', true), "
    "(7, 4, NULL, '2026-02-02', true), (8, 5, 1000, '2026-01-02', true), "
    "(9, 7, 1000, '2026-01-02', true), (10, 1, 1000, '2026-01-02', false), "
    "(11, 1, 1000, '2026-03-01', true), (12, NULL, 1000, '2026-01-02', true)",
]
FILTERS = [{"field": "accepted", "op": "eq", "value": True}]
DATE_RANGE = {"field": "recorded_on", "start": "2026-01-01", "end": "2026-03-01"}
REGION = {"field": "teams.region"}


def percentile(p: float, field: str = "value") -> dict[str, Any]:
    return {"agg": "percentile", "field": field, "percentile": p, "alias": f"p{p}"}


def median(field: str = "value") -> dict[str, Any]:
    return {"agg": "median", "field": field, "alias": "middle"}


PER = {
    "group_by": [{"field": "team_id"}],
    "metrics": [{"agg": "sum", "field": "value", "alias": "total"}],
}


@pytest.fixture
def stats_registry() -> Registry:
    return Registry.model_validate(
        {
            "schema_version": 1,
            "draft": False,
            "entities": {
                "samples": {
                    "table": "samples",
                    "primary_key": ["id"],
                    "fields": {
                        "id": {"column": "id", "type": "integer"},
                        "team_id": {"column": "team_id", "type": "integer"},
                        "value": {"column": "value", "type": "integer", "aggregatable": True},
                        "recorded_on": {"column": "recorded_on", "type": "date"},
                        "accepted": {"column": "accepted", "type": "boolean"},
                    },
                },
                "teams": {
                    "table": "teams",
                    "label": "name",
                    "primary_key": ["id"],
                    "fields": {
                        "id": {"column": "id", "type": "integer", "hidden": True},
                        "name": {"column": "name", "type": "text"},
                        "region": {"column": "region", "type": "text"},
                    },
                },
            },
            "relationships": [
                {
                    "from_entity": "samples",
                    "from_field": "team_id",
                    "to_entity": "teams",
                    "to_field": "id",
                    "source": "declared",
                },
            ],
        }
    )


@pytest.fixture(params=["sqlite", "postgresql"])
def engine(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Engine]:
    if request.param == "sqlite":
        with sqlite_db(tmp_path / "stats.sqlite", STATEMENTS) as db:
            yield db
    else:
        with pg_db(
            request.getfixturevalue("pg_owner"), "askwell_test_group_stats", STATEMENTS
        ) as db:
            yield db


def check(registry: Registry, **changes: Any) -> QueryPlan:
    intent = Intent.model_validate(
        {
            "intent_type": "grouped_summary",
            "entity": "samples",
            "group_by": [REGION],
            "filters": FILTERS,
            "date_range": DATE_RANGE,
            **changes,
        }
    )
    result = validate(intent, registry, now=NOW)
    assert result.plan is not None, result.issues
    return result.plan


def test_percentiles_and_median_per_region(engine: Engine, stats_registry: Registry) -> None:
    plan = check(
        stats_registry,
        metrics=[median(), percentile(25), percentile(50), percentile(75), {"agg": "count"}],
    )
    rows = run(engine, build(plan)).rows
    assert rows == [
        ("east", 90, 90, 90, 90, 1),
        ("north", None, None, None, None, 1),
        ("west", 10, 7, 10, 14, 5),
    ]
    assert all(middle == p50 for _, middle, _, p50, _, _ in rows)
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            expected = conn.execute(
                text("""
                SELECT percentile_cont(ARRAY[0.25, 0.5, 0.75]) WITHIN GROUP (ORDER BY value)
                FROM samples WHERE team_id IN (1, 2) AND accepted AND recorded_on < '2026-03-01'
            """)
            ).scalar_one()
        assert tuple(expected) == rows[-1][2:5]


def test_stats_keep_group_identity_and_no_rows_means_no_groups(
    engine: Engine, stats_registry: Registry
) -> None:
    plan = check(
        stats_registry,
        group_by=[{"field": "teams.name"}],
        metrics=[percentile(75)],
    )
    assert run(engine, build(plan)).rows[:2] == [("Twin", 7), ("Twin", 18)]
    empty = check(
        stats_registry,
        metrics=[median(), percentile(90)],
        filters=[{"field": "id", "op": "eq", "value": 0}],
    )
    assert run(engine, build(empty)).rows == []


def test_stats_with_empty_summary_and_date_series(engine: Engine, stats_registry: Registry) -> None:
    summary = check(
        stats_registry,
        intent_type="summary",
        group_by=[],
        metrics=[median(), percentile(50), percentile(90)],
        filters=[{"field": "id", "op": "eq", "value": 0}],
    )
    assert run(engine, build(summary)).rows == [(None, None, None)]
    series = check(
        stats_registry,
        intent_type="date_series",
        group_by=[],
        grain="month",
        date_range={"start": "2026-01-01", "end": "2026-03-01"},
        filters=[*FILTERS, {"field": "team_id", "op": "lte", "value": 4}],
        series=[
            {
                "metric": {"agg": "percentile", "field": "value", "percentile": 75},
                "date_field": "recorded_on",
                "alias": "p75",
            },
            {
                "metric": {"agg": "median", "field": "value"},
                "date_field": "recorded_on",
                "alias": "middle",
            },
        ],
    )
    rows = run(engine, build(series)).rows
    assert [(str(period), p75, middle) for period, p75, middle in rows] == [
        ("2026-01-01", 20, 12),
        ("2026-02-01", None, None),
    ]


def test_outer_grouping_rolls_up_each_inner_group_once(
    engine: Engine, stats_registry: Registry
) -> None:
    metrics = [
        {"agg": "count"},
        *({"agg": agg, "field": "total"} for agg in ("sum", "avg", "min", "max")),
        median("total"),
        percentile(50, "total"),
        percentile(75, "total"),
    ]
    plan = check(stats_registry, per=PER, metrics=metrics)
    assert run(engine, build(plan)).rows == [
        ("east", 1, 90, 90, 90, 90, 90, 90, 90),
        ("north", 1, None, None, None, None, None, None, None),
        ("west", 2, 44, 22, 12, 32, 22, 22, 27),
    ]
    ordered = check(
        stats_registry,
        per={**PER, "group_by": [{"field": "teams.name"}]},
        metrics=metrics,
        having=[{"metric": "p75", "op": "gt", "value": 0}],
        order_by=[{"target": "p75", "direction": "desc"}],
        limit=1,
    )
    assert [row[0] for row in run(engine, build(ordered, peek=True)).rows] == ["east", "west"]


@pytest.mark.parametrize(
    ("changes", "off", "code"),
    [
        ({"metrics": [median()]}, {"grouped_stats"}, "median_misuse"),
        ({"metrics": [percentile(75)]}, {"grouped_stats"}, "feature_off"),
        ({"metrics": [{"agg": "percentile", "field": "value"}]}, set(), "percentile_misuse"),
        ({"metrics": [{**percentile(75), "distinct": True}]}, set(), "percentile_misuse"),
        ({"metrics": [{**percentile(75), "where": FILTERS}]}, set(), "percentile_misuse"),
        ({"metrics": [{**percentile(75), "field": "teams.region"}]}, set(), "aggregate_type"),
        ({"metrics": [{"agg": "count", "percentile": 75}]}, set(), "percentile_misuse"),
        ({"per": PER}, {"per_group"}, "per_misuse"),
        ({"per": PER}, {"two_step"}, "feature_off"),
        ({"per": PER, "group_by": [{"field": "accepted"}]}, set(), "per_misuse"),
        (
            {"per": {**PER, "group_by": [{"field": "recorded_on", "grain": "month"}]}},
            set(),
            "per_misuse",
        ),
        (
            {"per": {**PER, "metrics": [percentile(25)]}, "metrics": [percentile(75, "p25")]},
            set(),
            "percentile_misuse",
        ),
        (
            {
                "entity": "teams",
                "group_by": [{"field": "region"}],
                "metrics": [percentile(75, "samples.value")],
            },
            set(),
            "fan_out",
        ),
        (
            {
                "metrics": [
                    percentile(75),
                    {"agg": "ratio", "numerator": "p75", "denominator": "p75"},
                ]
            },
            set(),
            "percentile_misuse",
        ),
        (
            {
                "metrics": [
                    percentile(75),
                    {"agg": "calc", "op": "add", "left": "p75", "right": "p75"},
                ]
            },
            set(),
            "percentile_misuse",
        ),
    ],
)
def test_unsafe_or_disabled_statistics_and_per_groups_are_refused(
    stats_registry: Registry, changes: dict[str, Any], off: set[str], code: str
) -> None:
    intent = Intent.model_validate(
        {
            "intent_type": "grouped_summary",
            "entity": "samples",
            "group_by": [REGION],
            "metrics": [{"agg": "count"}],
            **changes,
        }
    )
    result = validate(intent, stats_registry, now=NOW, features=ALL - off)
    assert result.plan is None
    assert code in {issue.code for issue in result.issues}


@pytest.mark.parametrize("p", [0, 100, -1, 101, "50", True, float("nan"), float("inf")])
def test_percentile_parameter_is_a_number_strictly_between_zero_and_100(p: Any) -> None:
    with pytest.raises(ValidationError, match="percentile"):
        Intent.model_validate({"intent_type": "summary", "metrics": [percentile(p)]})


@pytest.mark.parametrize("extra", [{"per": PER}, {"order_by": [{"target": "total"}]}, {"limit": 1}])
def test_per_cannot_nest_or_sort_or_limit_the_inner_rows(extra: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Intent.model_validate({"intent_type": "grouped_summary", "per": {**PER, **extra}})


def test_grouped_percentile_can_order_a_ranking_with_existing_group_metrics(
    engine: Engine, stats_registry: Registry
) -> None:
    plan = check(
        stats_registry,
        group_by=[REGION, {"field": "teams.name"}],
        metrics=[
            percentile(75),
            {"agg": "count", "alias": "n"},
            {"agg": "share", "of": "n", "within": ["teams.region"], "alias": "part"},
        ],
        rank_within={
            "within": ["teams.region"],
            "order_by": [{"target": "p75", "direction": "desc"}],
            "limit": 1,
        },
    )
    assert run(engine, build(plan)).rows == [
        ("east", "Solo", 90, 1, 1.0),
        ("north", "Null samples", None, 1, 1.0),
        ("west", "Twin", 18, 3, 0.6),
    ]
