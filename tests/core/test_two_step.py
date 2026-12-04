from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

from askwell.core.executor import run
from askwell.core.features import ALL
from askwell.core.intent import Intent
from askwell.core.registry import EntityDef, FieldDef, Registry
from askwell.core.sqlbuild import build
from askwell.core.validate import ValidationResult, validate
from tests.core.conftest import NOW
from tests.core.dual import pg_db, sqlite_db

STATEMENTS = [
    "CREATE TABLE order_lines (line_id INTEGER PRIMARY KEY, order_id TEXT, order_status TEXT, "
    "product_family TEXT, line_total_usd INTEGER, ordered_on DATE)",
    "INSERT INTO order_lines VALUES "
    "(1, 'A', 'Open', 'p', 10, '2026-01-01'), "
    "(2, 'A', 'Open', 'q', 20, '2026-01-01'), "
    "(3, 'B', 'Open', 'p', 30, '2026-01-15'), "
    "(4, 'B', 'Open', 'p', 40, '2026-01-15'), "
    "(5, 'C', 'Open', 'p', 50, '2026-02-02'), "
    "(6, 'C', 'Open', 'q', 60, '2026-02-02'), "
    "(7, 'D', 'Open', 'q', 70, '2026-02-10'), "
    "(8, 'D', 'Open', 'q', 80, '2026-02-10'), "
    "(9, 'E', 'Cancelled', 'q', 1000, '2026-03-01'), "
    "(10, NULL, 'Open', 'q', 900, '2026-03-02'), "
    "(11, 'A', NULL, 'r', 800, '2026-01-01'), "
    "(12, 'D', 'Open', 'q', NULL, '2026-02-10')",
]
MEDIAN = {"agg": "median", "field": "line_total_usd", "alias": "middle"}
NOT_CANCELLED = {"field": "order_status", "op": "neq", "value": "Cancelled"}


@pytest.fixture
def orders() -> Registry:
    return Registry(
        schema_version=1,
        draft=False,
        entities={
            "order_lines": EntityDef(
                table="order_lines",
                primary_key=["line_id"],
                fields={
                    "line_id": FieldDef(column="line_id", type="integer", hidden=True),
                    "order_id": FieldDef(column="order_id", type="text"),
                    "order_status": FieldDef(column="order_status", type="text"),
                    "product_family": FieldDef(column="product_family", type="text"),
                    "line_total_usd": FieldDef(
                        column="line_total_usd", type="integer", aggregatable=True
                    ),
                    "ordered_on": FieldDef(column="ordered_on", type="date", aggregatable=True),
                },
            )
        },
    )


@pytest.fixture(params=["sqlite", "postgresql"])
def engine(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Engine]:
    if request.param == "sqlite":
        with sqlite_db(tmp_path / "orders.sqlite", STATEMENTS) as db:
            yield db
    else:
        with pg_db(request.getfixturevalue("pg_owner"), "askwell_test_two_step", STATEMENTS) as db:
            yield db


def _validate(orders: Registry, features: frozenset[str] = ALL, **intent: Any) -> ValidationResult:
    return validate(
        Intent.model_validate({"intent_type": "summary", "entity": "order_lines", **intent}),
        orders,
        now=NOW,
        features=features,
    )


def _rows(engine: Engine, orders: Registry, **intent: Any) -> list[tuple[Any, ...]]:
    result = _validate(orders, **intent)
    assert result.plan is not None, result.issues
    return run(engine, build(result.plan)).rows


def test_plain_median_ignores_null_values_and_coexists_with_count(
    engine: Engine, orders: Registry
) -> None:
    assert _rows(engine, orders, metrics=[MEDIAN]) == [(60,)]
    assert _rows(engine, orders, metrics=[MEDIAN, {"agg": "count"}]) == [(60, 12)]


def test_neq_excludes_cancelled_and_blank_statuses(engine: Engine, orders: Registry) -> None:
    assert _rows(engine, orders, metrics=[MEDIAN, {"agg": "count"}], filters=[NOT_CANCELLED]) == [
        (50, 10)
    ]


@pytest.mark.parametrize("status", ["Missing", "Open"])
def test_median_of_no_values_is_null(engine: Engine, orders: Registry, status: str) -> None:
    filters = [
        {"field": "order_status", "op": "eq", "value": status},
        {"field": "line_total_usd", "op": "is_null", "value": True},
    ]
    assert _rows(engine, orders, metrics=[MEDIAN], filters=filters) == [(None,)]


def test_median_can_read_computed_and_duration_fields(engine: Engine, orders: Registry) -> None:
    metrics = [
        {
            "agg": "median",
            "field": {"op": "add", "left": "line_total_usd", "right": "line_total_usd"},
        },
        {"agg": "median", "field": {"days_between": ["ordered_on", "ordered_on"]}},
    ]
    assert _rows(engine, orders, metrics=metrics) == [(120, 0)]


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"metrics": [{**MEDIAN, "field": "order_status"}]}, "aggregate_type"),
        ({"metrics": [{**MEDIAN, "field": "line_id"}]}, "hidden_field"),
        ({"metrics": [{**MEDIAN, "distinct": True}]}, "median_misuse"),
        ({"metrics": [{**MEDIAN, "where": [NOT_CANCELLED]}]}, "median_misuse"),
        ({"intent_type": "grouped_summary", "group_by": [{"field": "order_id"}]}, "median_misuse"),
        (
            {
                "intent_type": "date_series",
                "metrics": [],
                "grain": "month",
                "series": [
                    {
                        "metric": {"agg": "median", "field": "line_total_usd"},
                        "date_field": "ordered_on",
                        "alias": "middle",
                    }
                ],
            },
            "median_misuse",
        ),
        (
            {"metrics": [MEDIAN, {"agg": "ratio", "numerator": "middle", "denominator": "middle"}]},
            "median_misuse",
        ),
    ],
)
def test_median_refusals(orders: Registry, overrides: dict[str, Any], code: str) -> None:
    intent: dict[str, Any] = {"metrics": [MEDIAN], **overrides}
    result = _validate(orders, **intent)
    assert result.plan is None
    assert code in result.codes


def test_median_feature_off(orders: Registry) -> None:
    result = _validate(orders, features=ALL - {"median"}, metrics=[MEDIAN])
    assert result.plan is None
    assert result.codes == ["feature_off"]
