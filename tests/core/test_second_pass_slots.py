"""The full form's slots (second pass): keep-zero related totals, calc metrics and
three-field computed values. Each validates, refuses what it cannot make safe, builds
the expected SQL and returns the same rows on SQLite and Postgres."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine

from askwell.core.executor import run
from askwell.core.features import ALL, Features
from askwell.core.intent import Intent
from askwell.core.registry import EntityDef, FieldDef, Registry, Relationship
from askwell.core.sqlbuild import build, compile_sql
from askwell.core.validate import ValidationResult, validate
from tests.core.conftest import NOW
from tests.core.dual import pg_db, sqlite_db

STATEMENTS = [
    "CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, region TEXT)",
    "CREATE TABLE sites (id INTEGER PRIMARY KEY, customer_id INTEGER, name TEXT)",
    "CREATE TABLE techs (id INTEGER PRIMARY KEY, name TEXT, pin TEXT)",
    "CREATE TABLE jobs (id INTEGER PRIMARY KEY, site_id INTEGER, tech_id INTEGER, "
    "helper_id INTEGER, status TEXT, qty INTEGER, price NUMERIC, cost NUMERIC, opened DATE)",
    "CREATE TABLE notes (id INTEGER PRIMARY KEY, job_id INTEGER, words INTEGER)",
    "INSERT INTO customers VALUES (1, 'Acme', 'north'), (2, 'Bolt', 'north'), "
    "(3, 'Cora', 'south'), (4, 'Dune', 'south')",
    "INSERT INTO sites VALUES (10, 1, 'A1'), (11, 1, 'A2'), (12, 2, 'B1'), (13, 4, 'D1')",
    "INSERT INTO techs VALUES (1, 'Ann', 'x1'), (2, 'Bo', 'y2'), (3, 'Cy', 'z3')",
    "INSERT INTO jobs VALUES "
    "(100, 10, 1, 2, 'open', 2, 10, 4, '2026-01-05'), "
    "(101, 10, 1, NULL, 'done', 1, 20, 5, '2026-01-20'), "
    "(102, 11, 2, 1, 'open', 3, 5, 5, '2026-02-03'), "
    "(103, 12, 2, NULL, 'done', NULL, 8, 2, '2026-02-10'), "
    "(104, 12, 1, NULL, 'done', 4, 1, 3, '2026-04-01')",
    "INSERT INTO notes VALUES (1, 100, 5), (2, 100, 7)",
]


def _entity(table: str, fields: dict[str, FieldDef], label: str | None = None) -> EntityDef:
    return EntityDef(table=table, primary_key=["id"], label=label, fields=fields)


def _int(column: str, aggregatable: bool = False) -> FieldDef:
    return FieldDef(column=column, type="integer", aggregatable=aggregatable)


def _text(column: str, hidden: bool = False) -> FieldDef:
    return FieldDef(column=column, type="text", hidden=hidden)


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry(
        schema_version=1,
        draft=False,
        entities={
            "customers": _entity(
                "customers",
                {
                    "id": _int("id"),
                    "name": _text("name"),
                    "region": _text("region"),
                },
                label="name",
            ),
            "sites": _entity(
                "sites",
                {
                    "id": _int("id"),
                    "customer_id": _int("customer_id"),
                    "name": _text("name"),
                },
                label="name",
            ),
            "techs": _entity(
                "techs",
                {
                    "id": _int("id"),
                    "name": _text("name"),
                    "pin": _text("pin", hidden=True),
                },
                label="name",
            ),
            "jobs": _entity(
                "jobs",
                {
                    "id": _int("id"),
                    "site_id": _int("site_id"),
                    "tech_id": _int("tech_id"),
                    "helper_id": _int("helper_id"),
                    "status": _text("status"),
                    "qty": _int("qty", aggregatable=True),
                    "price": FieldDef(column="price", type="number", aggregatable=True),
                    "cost": FieldDef(column="cost", type="number", aggregatable=True),
                    "opened": FieldDef(column="opened", type="date", aggregatable=True),
                },
            ),
            "notes": _entity(
                "notes",
                {"id": _int("id"), "job_id": _int("job_id"), "words": _int("words")},
            ),
        },
        relationships=[
            Relationship(from_entity=a, from_field=b, to_entity=c, to_field="id", source="declared")
            for a, b, c in [
                ("sites", "customer_id", "customers"),
                ("jobs", "site_id", "sites"),
                ("jobs", "tech_id", "techs"),
                ("jobs", "helper_id", "techs"),
                ("notes", "job_id", "jobs"),
            ]
        ],
    )


@pytest.fixture(scope="module", params=["sqlite", "postgresql"])
def engine(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Engine]:
    if request.param == "sqlite":
        path = tmp_path_factory.mktemp("slots") / "slots.sqlite"
        with sqlite_db(path, STATEMENTS) as db:
            yield db
    else:
        with pg_db(request.getfixturevalue("pg_owner"), "askwell_test_slots", STATEMENTS) as db:
            yield db


def _check(registry: Registry, features: Features = ALL, **intent: Any) -> ValidationResult:
    return validate(Intent.model_validate(intent), registry, now=NOW, features=features)


def _codes(registry: Registry, features: Features = ALL, **intent: Any) -> list[str]:
    result = _check(registry, features, **intent)
    assert result.plan is None
    return result.codes


def _rows(engine: Engine, registry: Registry, **intent: Any) -> list[tuple[Any, ...]]:
    result = _check(registry, **intent)
    assert result.plan is not None, result.issues
    return run(engine, build(result.plan)).rows


def _per_customer(*metrics: dict[str, Any], **rest: Any) -> dict[str, Any]:
    return {
        "intent_type": "grouped_summary",
        "entity": "customers",
        "group_by": [{"field": "name"}],
        "metrics": list(metrics),
        **rest,
    }


SITES = {"agg": "count", "related": "sites", "alias": "sites"}
JOBS = {"agg": "count", "related": "jobs", "alias": "jobs"}
OPEN = [{"field": "status", "op": "eq", "value": "open"}]


# Keep-zero related totals


def test_keep_zero_counts_related_rows_and_keeps_customers_with_none(
    engine: Engine, registry: Registry
) -> None:
    rows = _rows(engine, registry, **_per_customer(SITES))
    assert rows == [(1, "Acme", 2), (2, "Bolt", 1), (3, "Cora", 0), (4, "Dune", 1)]


def test_keep_zero_follows_a_chain_of_links_and_filters_the_related_rows(
    engine: Engine, registry: Registry
) -> None:
    open_jobs = {**JOBS, "alias": "open_jobs", "where": OPEN}
    rows = _rows(engine, registry, **_per_customer(JOBS, open_jobs))
    assert rows == [(1, "Acme", 3, 2), (2, "Bolt", 2, 0), (3, "Cora", 0, 0), (4, "Dune", 0, 0)]


def test_keep_zero_sums_a_related_field_as_an_integer(engine: Engine, registry: Registry) -> None:
    qty = {"agg": "sum", "related": "jobs", "field": "qty", "alias": "units"}
    rows = _rows(engine, registry, **_per_customer(qty))
    assert rows == [(1, "Acme", 6), (2, "Bolt", 4), (3, "Cora", 0), (4, "Dune", 0)]
    assert all(type(units) is int for *_, units in rows)


def test_keep_zero_counts_a_related_field_and_sums_a_decimal_one(
    engine: Engine, registry: Registry
) -> None:
    filled = {"agg": "count", "related": "jobs", "field": "qty", "alias": "with_qty"}
    billed = {"agg": "sum", "related": "jobs", "field": "price", "alias": "billed"}
    rows = _rows(engine, registry, **_per_customer(filled, billed))
    assert rows == [(1, "Acme", 3, 35), (2, "Bolt", 1, 9), (3, "Cora", 0, 0), (4, "Dune", 0, 0)]


def test_keep_zero_never_multiplies_the_base_rows(engine: Engine, registry: Registry) -> None:
    intent = {
        "intent_type": "grouped_summary",
        "entity": "customers",
        "group_by": [{"field": "region"}],
        "metrics": [{"agg": "count", "alias": "customers"}, SITES, JOBS],
    }
    assert _rows(engine, registry, **intent) == [("north", 2, 3, 5), ("south", 2, 1, 0)]
    summary = {"intent_type": "summary", "entity": "customers", "metrics": [JOBS]}
    assert _rows(engine, registry, **summary) == [(5,)]


def test_keep_zero_takes_a_named_link(engine: Engine, registry: Registry) -> None:
    def per_tech(link: str) -> dict[str, Any]:
        return {
            "intent_type": "grouped_summary",
            "entity": "techs",
            "group_by": [{"field": "name"}],
            "metrics": [{"agg": "count", "related": f"jobs@{link}", "alias": "jobs"}],
        }

    assert _rows(engine, registry, **per_tech("tech_id")) == [
        (1, "Ann", 3),
        (2, "Bo", 2),
        (3, "Cy", 0),
    ]
    assert _rows(engine, registry, **per_tech("helper_id")) == [
        (1, "Ann", 1),
        (2, "Bo", 1),
        (3, "Cy", 0),
    ]
    unnamed = per_tech("tech_id")
    unnamed["metrics"] = [{"agg": "count", "related": "jobs"}]
    assert _codes(registry, **unnamed) == ["ambiguous_path"]


def test_keep_zero_sorts_filters_and_feeds_a_ratio(engine: Engine, registry: Registry) -> None:
    intent = _per_customer(
        SITES,
        JOBS,
        {"agg": "ratio", "numerator": "jobs", "denominator": "sites", "alias": "per_site"},
        having=[{"metric": "jobs", "op": "lt", "value": 3}],
        order_by=[{"target": "sites", "direction": "desc"}],
    )
    assert _rows(engine, registry, **intent) == [
        (2, "Bolt", 1, 2, 2.0),
        (4, "Dune", 1, 0, 0.0),
        (3, "Cora", 0, 0, None),
    ]


def test_keep_zero_sql_totals_related_rows_before_joining_them(registry: Registry) -> None:
    result = _check(registry, **_per_customer({**JOBS, "where": OPEN}))
    assert result.plan is not None
    sql, params = compile_sql(build(result.plan), "sqlite")
    assert "LEFT OUTER JOIN (SELECT h0_2.id AS k, count(*) AS v" in sql
    assert "GROUP BY h0_2.id) AS related_0 ON related_0.k = t0.id" in sql
    assert "coalesce(related_0.v, 0)" in sql
    assert list(params.values()) == ["open"]


@pytest.mark.parametrize(
    ("metric", "code"),
    [
        ({"agg": "avg", "related": "jobs", "field": "qty"}, "related_misuse"),
        ({"agg": "count_distinct", "related": "jobs", "field": "status"}, "related_misuse"),
        (
            {"agg": "count", "related": "jobs", "field": "status", "distinct": True},
            "related_misuse",
        ),
        ({"agg": "sum", "related": "jobs"}, "value_shape"),
        ({"agg": "sum", "related": "jobs", "field": "status"}, "aggregate_type"),
        ({"agg": "sum", "related": "jobs", "field": "tech_id"}, "not_aggregatable"),
        ({"agg": "count", "related": "techs"}, "ambiguous_path"),
        ({"agg": "count", "related": "customers"}, "has_link"),
        ({"agg": "count", "related": "nowhere"}, "unknown_entity"),
        ({"agg": "count", "related": "jobs", "field": "notes.words"}, "one_to_many_join"),
        ({"agg": "count", "related": "jobs", "field": "techs@tech_id.pin"}, "hidden_field"),
        (
            {
                "agg": "count",
                "related": "jobs",
                "where": [{"field": "techs@tech_id.pin", "op": "eq", "value": "x1"}],
            },
            "hidden_field",
        ),
    ],
)
def test_keep_zero_refuses_what_it_cannot_total_safely(
    registry: Registry, metric: dict[str, Any], code: str
) -> None:
    assert _codes(registry, **_per_customer(metric)) == [code]


def test_keep_zero_is_a_top_level_metric_only(registry: Registry) -> None:
    per = {
        "intent_type": "summary",
        "entity": "customers",
        "per": {"group_by": [{"field": "region"}], "metrics": [SITES]},
        "metrics": [{"agg": "count"}],
    }
    assert _codes(registry, **per) == ["related_misuse"]
    outer = {**per, "per": {"group_by": [{"field": "region"}], "metrics": [{"agg": "count"}]}}
    outer["metrics"] = [{"agg": "count", "related": "sites"}]
    assert _codes(registry, **outer) == ["per_misuse"]
    series = {
        "intent_type": "date_series",
        "entity": "jobs",
        "grain": "month",
        "series": [
            {"metric": {"agg": "count", "related": "notes"}, "date_field": "opened", "alias": "n"}
        ],
    }
    assert _codes(registry, **series) == ["series_shape"]
    off = ALL - {"keep_zero"}
    assert _codes(registry, off, **_per_customer(SITES)) == ["feature_off"]


# Calc metrics

JAN = [{"field": "opened", "op": "lt", "value": "2026-02-01"}]
LATER = [{"field": "opened", "op": "gte", "value": "2026-02-01"}]


def _per_site(*metrics: dict[str, Any], **rest: Any) -> dict[str, Any]:
    return {
        "intent_type": "grouped_summary",
        "entity": "jobs",
        "group_by": [{"field": "sites.name"}],
        "metrics": [
            {"agg": "count", "where": JAN, "alias": "jan"},
            {"agg": "count", "where": LATER, "alias": "later"},
            *metrics,
        ],
        **rest,
    }


def _calc(
    op: str, left: str = "jan", right: str = "later", alias: str = "change"
) -> dict[str, Any]:
    return {"agg": "calc", "op": op, "left": left, "right": right, "alias": alias}


def test_calc_subtracts_two_filtered_metrics(engine: Engine, registry: Registry) -> None:
    rows = _rows(engine, registry, **_per_site(_calc("subtract")))
    assert rows == [(10, "A1", 2, 0, 2.0), (11, "A2", 0, 1, -1.0), (12, "B1", 0, 2, -2.0)]


def test_calc_divide_by_zero_is_empty_and_other_ops_compute(
    engine: Engine, registry: Registry
) -> None:
    rows = _rows(
        engine,
        registry,
        **_per_site(
            _calc("divide", alias="q"),
            _calc("add", alias="a"),
            _calc("multiply", alias="m"),
        ),
    )
    assert [row[2:] for row in rows] == [
        (2, 0, None, 2.0, 0.0),
        (0, 1, 0.0, 1.0, 0.0),
        (0, 2, 0.0, 2.0, 0.0),
    ]


def test_calc_sorts_filters_and_feeds_a_ratio(engine: Engine, registry: Registry) -> None:
    fraction = {
        "agg": "ratio",
        "numerator": "change",
        "denominator": "later",
        "as_percent": True,
        "alias": "pct",
    }
    intent = _per_site(
        _calc("subtract"),
        fraction,
        having=[{"metric": "change", "op": "lt", "value": 0}],
        order_by=[{"target": "change", "direction": "asc"}],
    )
    assert _rows(engine, registry, **intent) == [
        (12, "B1", 0, 2, -2.0, -100.0),
        (11, "A2", 0, 1, -1.0, -100.0),
    ]


@pytest.mark.parametrize(
    ("metric", "code"),
    [
        (_calc("subtract", right="missing"), "calc_ref"),
        (_calc("subtract", right="change"), "calc_ref"),
        ({**_calc("subtract"), "field": "qty"}, "calc_shape"),
        ({**_calc("subtract"), "where": OPEN}, "calc_shape"),
        ({"agg": "calc", "op": "subtract", "left": "jan", "alias": "x"}, "calc_shape"),
        ({"agg": "count", "op": "add", "left": "jan", "right": "later"}, "calc_shape"),
        ({"agg": "ratio", "numerator": "jan", "denominator": "later", "op": "add"}, "calc_shape"),
    ],
)
def test_calc_refuses_bad_shapes_and_references(
    registry: Registry, metric: dict[str, Any], code: str
) -> None:
    assert code in _codes(registry, **_per_site(metric))


def test_calc_reads_plain_metrics_only(registry: Registry) -> None:
    ratio = {"agg": "ratio", "numerator": "jan", "denominator": "later", "alias": "r"}
    assert _codes(registry, **_per_site(ratio, _calc("add", right="r"))) == ["calc_ref"]
    twice = _per_site(_calc("add", alias="c1"), _calc("add", left="c1", alias="c2"))
    assert _codes(registry, **twice) == ["calc_ref"]
    first = {"agg": "min", "field": "opened", "alias": "first"}
    assert _codes(registry, **_per_site(first, _calc("subtract", left="first"))) == ["calc_ref"]
    median = {
        "intent_type": "summary",
        "entity": "jobs",
        "metrics": [
            {"agg": "median", "field": "qty", "alias": "mid"},
            {"agg": "count", "alias": "n"},
            _calc("subtract", left="mid", right="n"),
        ],
    }
    assert _codes(registry, **median) == ["median_misuse"]
    assert _codes(registry, ALL - {"metric_math"}, **_per_site(_calc("add"))) == ["feature_off"]


# Three-field computed values

MARGIN = {
    "op": "multiply",
    "left": "qty",
    "right": {"op": "subtract", "left": "price", "right": "cost"},
}


def test_three_field_value_computes_per_row(engine: Engine, registry: Registry) -> None:
    intent = {
        "intent_type": "grouped_summary",
        "entity": "jobs",
        "group_by": [{"field": "sites.name"}],
        "metrics": [{"agg": "sum", "field": MARGIN, "alias": "margin"}],
    }
    assert _rows(engine, registry, **intent) == [
        (10, "A1", 27.0),
        (11, "A2", 0.0),
        (12, "B1", -8.0),
    ]
    listed = {
        "intent_type": "row_list",
        "entity": "jobs",
        "select": ["id", {**MARGIN, "alias": "margin"}],
        "filters": [{"field": MARGIN, "op": "gt", "value": 0}],
        "order_by": [{"target": "margin", "direction": "desc"}],
    }
    assert _rows(engine, registry, **listed) == [(101, 15.0), (100, 12.0)]


def test_three_field_value_takes_its_default_name_from_its_fields(registry: Registry) -> None:
    intent = {"intent_type": "row_list", "entity": "jobs", "select": [MARGIN]}
    result = _check(registry, **intent)
    assert result.plan is not None
    assert result.plan.select[0].label == "qty_times_price_minus_cost"
    inner_alias = {**MARGIN, "right": {**MARGIN["right"], "alias": "unit_margin"}}
    named = _check(registry, intent_type="row_list", entity="jobs", select=[inner_alias])
    assert named.plan is not None
    assert named.plan.select[0].label == "qty_times_price_minus_cost"


@pytest.mark.parametrize(
    ("expr", "features", "code"),
    [
        (MARGIN, ALL - {"computed3"}, "feature_off"),
        (MARGIN, ALL - {"computed"}, "feature_off"),
        ({"op": "add", "left": MARGIN["right"], "right": MARGIN["right"]}, ALL, "computed_type"),
        (
            {**MARGIN, "right": {"op": "add", "left": "price", "right": "status"}},
            ALL,
            "computed_type",
        ),
        (
            {**MARGIN, "right": {"op": "add", "left": "price", "right": "techs@tech_id.pin"}},
            ALL,
            "hidden_field",
        ),
        (
            {**MARGIN, "right": {"op": "add", "left": "price", "right": "notes.words"}},
            ALL,
            "fan_out",
        ),
    ],
)
def test_three_field_value_refusals(
    registry: Registry, expr: dict[str, Any], features: Features, code: str
) -> None:
    intent = {
        "intent_type": "summary",
        "entity": "jobs",
        "metrics": [{"agg": "sum", "field": expr}],
    }
    assert _codes(registry, features, **intent) == [code]


def test_nesting_deeper_than_one_level_does_not_parse() -> None:
    deeper = {**MARGIN, "right": {"op": "subtract", "left": "price", "right": MARGIN["right"]}}
    with pytest.raises(ValidationError):
        Intent.model_validate(
            {
                "intent_type": "summary",
                "entity": "jobs",
                "metrics": [{"agg": "sum", "field": deeper}],
            }
        )


def test_slot_sql_binds_every_value(registry: Registry) -> None:
    intent = _per_site(_calc("divide"))
    result = _check(registry, **intent)
    assert result.plan is not None
    sql, params = compile_sql(build(result.plan), "postgresql")
    assert "nullif(" in sql
    assert "2026-02-01" not in sql
    assert sorted(str(v) for v in params.values()) == ["2026-02-01", "2026-02-01"]
