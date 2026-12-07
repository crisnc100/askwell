"""The full form's window slots (second pass): a share of a coarser group's total, and
the top rows within each group. Each validates, refuses what it cannot make safe, cuts
ties within a group the way a top-N cuts them, and returns the same rows on SQLite and
Postgres."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine

from askwell.core.executor import Execution, Executor
from askwell.core.features import ALL, Features
from askwell.core.intent import Intent
from askwell.core.registry import EntityDef, FieldDef, Registry, Relationship
from askwell.core.sqlbuild import TIE_LABEL, build, compile_sql
from askwell.core.validate import ValidationResult, validate
from tests.core.conftest import NOW
from tests.core.dual import pg_db, sqlite_db

STATEMENTS = [
    "CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, region TEXT)",
    "CREATE TABLE techs (id INTEGER PRIMARY KEY, name TEXT, team TEXT, pin TEXT)",
    "CREATE TABLE jobs (id INTEGER PRIMARY KEY, customer_id INTEGER, tech_id INTEGER, "
    "status TEXT, amount NUMERIC, cost NUMERIC, hours INTEGER, done DATE)",
    "INSERT INTO customers VALUES (1, 'Acme', 'north'), (2, 'Bolt', 'north'), "
    "(3, 'Cora', 'north'), (4, 'Dune', 'south'), (5, 'Echo', 'south'), (6, 'Gale', 'west')",
    # Two technicians share a name; each is still its own group.
    "INSERT INTO techs VALUES (1, 'Ann', 'red', 'p1'), (2, 'Bo', 'red', 'p2'), "
    "(3, 'Ann', 'blue', 'p3'), (4, 'Cy', 'blue', 'p4')",
    "INSERT INTO jobs VALUES "
    "(100, 1, 1, 'done', 100, 60, 2, '2026-01-05'), "
    "(101, 1, 2, 'done', 50, 10, 1, '2026-01-20'), "
    "(102, 2, 2, 'done', 150, 100, 3, '2026-02-03'), "
    "(103, 3, 3, 'done', 40, 10, 1, '2026-02-10'), "
    "(104, 4, 3, 'done', 200, 50, 4, '2026-02-10'), "
    "(105, 4, 4, 'open', 70, 20, 2, '2026-03-01'), "
    "(106, 6, 4, 'done', 0, 0, 1, '2026-03-02'), "
    "(107, 6, 1, 'done', 0, 0, 1, '2026-03-03')",
    # The same visits, with no key, stored in opposite orders.
    "CREATE TABLE visits_a (site TEXT, visited DATE, note TEXT)",
    "CREATE TABLE visits_b (site TEXT, visited DATE, note TEXT)",
    "INSERT INTO visits_a VALUES ('s1', '2026-01-02', 'b'), ('s1', '2026-01-02', 'a'), "
    "('s1', '2026-01-01', 'c'), ('s2', '2026-01-05', 'd')",
    "INSERT INTO visits_b VALUES ('s2', '2026-01-05', 'd'), ('s1', '2026-01-01', 'c'), "
    "('s1', '2026-01-02', 'a'), ('s1', '2026-01-02', 'b')",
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
                {"id": _int("id"), "name": _text("name"), "region": _text("region")},
                label="name",
            ),
            "techs": _entity(
                "techs",
                {
                    "id": _int("id"),
                    "name": _text("name"),
                    "team": _text("team"),
                    "pin": _text("pin", hidden=True),
                },
                label="name",
            ),
            **{
                name: EntityDef(
                    table=name,
                    fields={
                        "site": _text("site"),
                        "visited": FieldDef(column="visited", type="date"),
                        "note": _text("note"),
                    },
                )
                for name in ("visits_a", "visits_b")
            },
            "jobs": _entity(
                "jobs",
                {
                    "id": _int("id"),
                    "customer_id": _int("customer_id"),
                    "tech_id": _int("tech_id"),
                    "status": _text("status"),
                    "amount": FieldDef(column="amount", type="number", aggregatable=True),
                    "cost": FieldDef(column="cost", type="number", aggregatable=True),
                    "hours": _int("hours", aggregatable=True),
                    "done": FieldDef(column="done", type="date"),
                },
            ),
        },
        relationships=[
            Relationship(from_entity=a, from_field=b, to_entity=c, to_field="id", source="declared")
            for a, b, c in [("jobs", "customer_id", "customers"), ("jobs", "tech_id", "techs")]
        ],
    )


@pytest.fixture(scope="module", params=["sqlite", "postgresql"])
def engine(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Engine]:
    if request.param == "sqlite":
        path = tmp_path_factory.mktemp("window") / "window.sqlite"
        with sqlite_db(path, STATEMENTS) as db:
            yield db
    else:
        with pg_db(request.getfixturevalue("pg_owner"), "askwell_test_window", STATEMENTS) as db:
            yield db


def _check(registry: Registry, features: Features = ALL, **intent: Any) -> ValidationResult:
    return validate(Intent.model_validate(intent), registry, now=NOW, features=features)


def _codes(registry: Registry, features: Features = ALL, **intent: Any) -> list[str]:
    result = _check(registry, features, **intent)
    assert result.plan is None
    return result.codes


def _run(engine: Engine, registry: Registry, **intent: Any) -> Execution:
    result = _check(registry, **intent)
    assert result.plan is not None, result.issues
    return Executor(engine).execute(result.plan)


def _rows(engine: Engine, registry: Registry, **intent: Any) -> list[tuple[Any, ...]]:
    return _run(engine, registry, **intent).result.rows


def _rounded(rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    return [tuple(round(v, 4) if isinstance(v, float) else v for v in row) for row in rows]


REVENUE = {"agg": "sum", "field": "amount", "alias": "revenue"}
JOBS = {"agg": "count", "alias": "jobs"}
DONE = [{"field": "status", "op": "eq", "value": "done"}]


def _by_region_customer(*metrics: dict[str, Any], **rest: Any) -> dict[str, Any]:
    return {
        "intent_type": "grouped_summary",
        "entity": "jobs",
        "group_by": [{"field": "customers.region"}, {"field": "customers.name"}],
        "metrics": list(metrics),
        **rest,
    }


def _share(of: str = "revenue", within: list[str] | None = None, **rest: Any) -> dict[str, Any]:
    within = ["customers.region"] if within is None else within
    return {"agg": "share", "of": of, "within": within, "alias": "region_share", **rest}


def _top(limit: int, target: str = "revenue", within: str = "customers.region") -> dict[str, Any]:
    return {
        "within": [within],
        "order_by": [{"target": target, "direction": "desc"}],
        "limit": limit,
    }


# A share of a coarser group's total


def test_share_divides_each_group_by_its_coarser_groups_total(
    engine: Engine, registry: Registry
) -> None:
    rows = _rows(engine, registry, **_by_region_customer(REVENUE, _share(), filters=DONE))
    assert _rounded(rows) == [
        ("north", 1, "Acme", 150, round(150 / 340, 4)),
        ("north", 2, "Bolt", 150, round(150 / 340, 4)),
        ("north", 3, "Cora", 40, round(40 / 340, 4)),
        ("south", 4, "Dune", 200, 1.0),
        # A region whose total is 0: the share is empty, never an error.
        ("west", 6, "Gale", 0, None),
    ]


def test_share_of_all_rows_and_as_a_percent(engine: Engine, registry: Registry) -> None:
    intent = {
        "intent_type": "grouped_summary",
        "entity": "jobs",
        "group_by": [{"field": "customers.region"}],
        "metrics": [JOBS, {"agg": "share", "of": "jobs", "within": [], "as_percent": True}],
    }
    assert _rounded(_rows(engine, registry, **intent)) == [
        ("north", 4, 50.0),
        ("south", 2, 25.0),
        ("west", 2, 25.0),
    ]


def test_share_is_taken_before_having_filters_groups(engine: Engine, registry: Registry) -> None:
    intent = _by_region_customer(
        REVENUE,
        _share(),
        filters=DONE,
        having=[{"metric": "region_share", "op": "gt", "value": 0.2}],
        order_by=[{"target": "region_share", "direction": "desc"}],
    )
    assert _rounded(_rows(engine, registry, **intent)) == [
        ("south", 4, "Dune", 200, 1.0),
        ("north", 1, "Acme", 150, round(150 / 340, 4)),
        ("north", 2, "Bolt", 150, round(150 / 340, 4)),
    ]


def test_share_of_a_keep_zero_total_keeps_items_with_none(
    engine: Engine, registry: Registry
) -> None:
    intent = {
        "intent_type": "grouped_summary",
        "entity": "customers",
        "group_by": [{"field": "region"}, {"field": "name"}],
        "metrics": [
            {"agg": "count", "related": "jobs", "alias": "jobs"},
            {"agg": "share", "of": "jobs", "within": ["region"], "alias": "region_share"},
        ],
    }
    assert _rounded(_rows(engine, registry, **intent)) == [
        ("north", 1, "Acme", 2, 0.5),
        ("north", 2, "Bolt", 1, 0.25),
        ("north", 3, "Cora", 1, 0.25),
        ("south", 4, "Dune", 2, 1.0),
        ("south", 5, "Echo", 0, 0.0),
        ("west", 6, "Gale", 2, 1.0),
    ]


def test_share_feeds_no_calc_or_ratio(registry: Registry) -> None:
    calc = {"agg": "calc", "op": "multiply", "left": "region_share", "right": "revenue"}
    assert _codes(registry, **_by_region_customer(REVENUE, _share(), calc)) == ["calc_ref"]
    ratio = {"agg": "ratio", "numerator": "region_share", "denominator": "revenue"}
    assert _codes(registry, **_by_region_customer(REVENUE, _share(), ratio)) == ["ratio_ref"]


@pytest.mark.parametrize(
    ("metrics", "code"),
    [
        ([{"agg": "avg", "field": "amount", "alias": "revenue"}, _share()], "share_misuse"),
        (
            [{"agg": "count_distinct", "field": "status", "alias": "revenue"}, _share()],
            "share_misuse",
        ),
        ([{**REVENUE, "distinct": True}, _share()], "share_misuse"),
        ([REVENUE, _share(of="missing")], "share_misuse"),
        ([REVENUE, _share(of="other")], "share_misuse"),
        ([REVENUE, _share(within=["customers.region", "customers.name"])], "share_misuse"),
        ([REVENUE, _share(within=["status"])], "share_misuse"),
        ([REVENUE, _share(within=["customers.region", "customers.region"])], "share_misuse"),
        ([REVENUE, {"agg": "share", "of": "revenue"}], "share_misuse"),
        ([REVENUE, _share(field="amount")], "share_misuse"),
        ([REVENUE, _share(where=DONE)], "share_misuse"),
        ([{**REVENUE, "within": ["customers.region"]}], "share_misuse"),
        ([{**REVENUE, "of": "revenue"}], "share_misuse"),
    ],
)
def test_share_refuses_what_it_cannot_divide_safely(
    registry: Registry, metrics: list[dict[str, Any]], code: str
) -> None:
    other = {"agg": "ratio", "numerator": "revenue", "denominator": "revenue", "alias": "other"}
    if any(m.get("of") == "other" for m in metrics):
        metrics = [*metrics, other]
    assert code in _codes(registry, **_by_region_customer(*metrics))


def test_share_belongs_to_a_grouped_summary_only(registry: Registry) -> None:
    summary = {"intent_type": "summary", "entity": "jobs", "metrics": [REVENUE, _share(within=[])]}
    assert _codes(registry, **summary) == ["share_misuse"]
    per = {
        "intent_type": "summary",
        "entity": "jobs",
        "per": {
            "group_by": [{"field": "customers.region"}],
            "metrics": [REVENUE, _share(within=[])],
        },
        "metrics": [{"agg": "count"}],
    }
    assert _codes(registry, **per) == ["share_misuse"]
    outer = {**per, "per": {"group_by": [{"field": "status"}], "metrics": [REVENUE]}}
    outer["metrics"] = [{"agg": "max", "field": "revenue", "of": "revenue", "within": []}]
    assert _codes(registry, **outer) == ["per_misuse"]
    series = {
        "intent_type": "date_series",
        "entity": "jobs",
        "grain": "month",
        "series": [
            {
                "metric": {"agg": "share", "of": "x", "within": []},
                "date_field": "done",
                "alias": "s",
            }
        ],
    }
    assert _codes(registry, **series) == ["series_shape"]
    off = ALL - {"share"}
    assert _codes(registry, off, **_by_region_customer(REVENUE, _share())) == ["feature_off"]


def test_share_sql_is_a_window_over_the_grouped_rows(registry: Registry) -> None:
    intent = _by_region_customer(REVENUE, _share(), filters=DONE)
    result = _check(registry, **intent)
    assert result.plan is not None
    sql, params = compile_sql(build(result.plan), "postgresql")
    assert "sum(sum(t0.amount)) OVER (PARTITION BY t1.region)" in sql
    assert "nullif(" in sql
    assert list(params.values()) == ["done"]


# The top rows within each group


def test_top_n_within_each_group_keeps_the_first_rows_by_a_metric(
    engine: Engine, registry: Registry
) -> None:
    execution = _run(engine, registry, **_by_region_customer(REVENUE, rank_within=_top(2)))
    assert execution.result.rows == [
        ("north", 1, "Acme", 150),
        ("north", 2, "Bolt", 150),
        ("south", 4, "Dune", 270),
        ("west", 6, "Gale", 0),
    ]
    assert not execution.tied_at_cutoff
    assert not execution.tied_within_group
    assert TIE_LABEL not in execution.result.columns


def test_top_n_within_a_group_says_when_the_next_row_ties(
    engine: Engine, registry: Registry
) -> None:
    """Acme and Bolt tie for first in the north on revenue from done jobs. Which one is
    kept follows the defined order inside ties (the group columns, key first), the same
    on both engines, and the answer says the cut fell inside a tie."""
    execution = _run(
        engine, registry, **_by_region_customer(REVENUE, filters=DONE, rank_within=_top(1))
    )
    assert execution.result.rows == [
        ("north", 1, "Acme", 150),
        ("south", 4, "Dune", 200),
        ("west", 6, "Gale", 0),
    ]
    assert execution.tied_within_group
    assert not execution.tied_at_cutoff
    two = _run(engine, registry, **_by_region_customer(REVENUE, filters=DONE, rank_within=_top(2)))
    assert [r[2] for r in two.result.rows] == ["Acme", "Bolt", "Dune", "Gale"]
    assert not two.tied_within_group


def test_a_tie_in_a_group_cut_by_the_global_limit_is_not_reported(
    engine: Engine, registry: Registry
) -> None:
    intent = _by_region_customer(
        REVENUE,
        filters=DONE,
        rank_within=_top(1),
        order_by=[{"target": "revenue", "direction": "desc"}],
        limit=1,
    )
    execution = _run(engine, registry, **intent)
    assert execution.result.rows == [("south", 4, "Dune", 200)]
    assert not execution.tied_at_cutoff
    assert not execution.tied_within_group


def test_top_n_within_groups_then_global_order_and_limit(
    engine: Engine, registry: Registry
) -> None:
    intent = _by_region_customer(
        REVENUE,
        _share(),
        filters=DONE,
        rank_within=_top(1),
        order_by=[{"target": "revenue", "direction": "desc"}],
        limit=2,
    )
    rows = _rounded(_rows(engine, registry, **intent))
    # The share is of the whole region, not only of the rows the ranking keeps.
    assert rows == [("south", 4, "Dune", 200, 1.0), ("north", 1, "Acme", 150, round(150 / 340, 4))]


def test_top_n_by_a_keep_zero_total_and_by_a_calc(engine: Engine, registry: Registry) -> None:
    keep_zero = {
        "intent_type": "grouped_summary",
        "entity": "customers",
        "group_by": [{"field": "region"}, {"field": "name"}],
        "metrics": [{"agg": "count", "related": "jobs", "alias": "jobs"}],
        "rank_within": {
            "within": ["region"],
            "order_by": [{"target": "jobs", "direction": "asc"}],
            "limit": 1,
        },
    }
    execution = _run(engine, registry, **keep_zero)
    assert execution.result.rows == [
        ("north", 2, "Bolt", 1),
        ("south", 5, "Echo", 0),
        ("west", 6, "Gale", 2),
    ]
    assert execution.tied_within_group  # Bolt and Cora both have one job
    margin = _by_region_customer(
        REVENUE,
        {"agg": "sum", "field": "cost", "alias": "spent"},
        {"agg": "calc", "op": "subtract", "left": "revenue", "right": "spent", "alias": "margin"},
        rank_within=_top(1, target="margin"),
    )
    assert _rounded(_rows(engine, registry, **margin)) == [
        ("north", 1, "Acme", 150, 70, 80.0),
        ("south", 4, "Dune", 270, 70, 200.0),
        ("west", 6, "Gale", 0, 0, 0.0),
    ]


def test_top_n_within_each_group_of_a_row_list(engine: Engine, registry: Registry) -> None:
    """Each technician's latest job. The two technicians named Ann are two groups."""
    intent = {
        "intent_type": "row_list",
        "entity": "jobs",
        "select": ["techs.name", "id", "done"],
        "rank_within": {
            "within": ["techs.name"],
            "order_by": [{"target": "done", "direction": "desc"}],
            "limit": 1,
        },
    }
    execution = _run(engine, registry, **intent)
    rows = [(name, job, str(done)) for name, job, done in execution.result.rows]
    assert rows == [
        ("Ann", 107, "2026-03-03"),
        ("Bo", 102, "2026-02-03"),
        ("Ann", 103, "2026-02-10"),
        ("Cy", 106, "2026-03-02"),
    ]
    # Ann (id 3) has two jobs on 2026-02-10; the lower job id is kept and the tie said.
    assert execution.tied_within_group


def test_a_row_list_ranking_sorts_by_its_own_order_then_peeks_for_a_global_tie(
    engine: Engine, registry: Registry
) -> None:
    intent = {
        "intent_type": "row_list",
        "entity": "jobs",
        "select": ["id"],
        "filters": DONE,
        "rank_within": {
            "within": ["customers.region"],
            "order_by": [{"target": "amount", "direction": "desc"}],
            "limit": 1,
        },
        "order_by": [{"target": "hours", "direction": "asc"}],
        "limit": 1,
    }
    execution = _run(engine, registry, **intent)
    # Kept per region: 102 (north, 3 hours), 104 (south, 4), 106 (west, 1; ties 107 on
    # amount, so the cut within west is a tie).
    assert execution.result.rows == [(106,)]
    assert execution.result.columns == ["id"]
    assert execution.tied_within_group
    assert not execution.tied_at_cutoff


def test_a_ranking_alone_builds_without_its_tie_column(registry: Registry) -> None:
    result = _check(registry, **_by_region_customer(REVENUE, rank_within=_top(1)))
    assert result.plan is not None
    sql, params = compile_sql(build(result.plan), "sqlite")
    assert TIE_LABEL not in sql
    assert "row_number() OVER (PARTITION BY t1.region" in sql
    assert list(params.values()) == [1]
    flagged, _ = compile_sql(build(result.plan, flag_ties=True), "sqlite")
    assert "lead(" in flagged


@pytest.mark.parametrize(
    ("rest", "code"),
    [
        ({"rank_within": _top(1, within="status")}, "rank_misuse"),
        (
            {"rank_within": {**_top(1), "within": ["customers.region", "customers.name"]}},
            "rank_misuse",
        ),
        ({"rank_within": {**_top(1), "within": ["customers.region"] * 2}}, "rank_misuse"),
        ({"rank_within": _top(1, target="region_share")}, "rank_misuse"),
        ({"rank_within": _top(1, target="customers.region")}, "invalid_order_by"),
        ({"rank_within": _top(1, target="nothing")}, "invalid_order_by"),
        ({"rank_within": _top(0)}, "limit_out_of_range"),
        ({"rank_within": _top(1001)}, "limit_out_of_range"),
        (
            {
                "rank_within": _top(1),
                "having": [{"metric": "revenue", "op": "gt", "value": 10}],
            },
            "rank_misuse",
        ),
    ],
)
def test_top_n_within_groups_refuses_what_it_cannot_rank_safely(
    registry: Registry, rest: dict[str, Any], code: str
) -> None:
    assert _codes(registry, **_by_region_customer(REVENUE, _share(), **rest)) == [code]


def test_top_n_within_groups_refuses_other_shapes(registry: Registry) -> None:
    summary = {"intent_type": "summary", "entity": "jobs", "metrics": [REVENUE]}
    assert _codes(registry, **summary, rank_within=_top(1)) == ["rank_misuse"]
    series = {
        "intent_type": "date_series",
        "entity": "jobs",
        "grain": "month",
        "series": [{"metric": {"agg": "count"}, "date_field": "done", "alias": "n"}],
        "rank_within": _top(1),
    }
    assert _codes(registry, **series) == ["rank_misuse"]
    refusal = {
        "intent_type": "unanswerable",
        "unanswerable_reason": "it needs something else",
        "rank_within": _top(1),
    }
    assert _codes(registry, **refusal) == ["intent_shape"]
    off = ALL - {"rank_within"}
    assert _codes(registry, off, **_by_region_customer(REVENUE, rank_within=_top(1))) == [
        "feature_off"
    ]


def test_a_row_list_ranking_refuses_hidden_and_many_side_fields(registry: Registry) -> None:
    def rows(within: str, entity: str = "jobs", target: str = "done") -> dict[str, Any]:
        return {
            "intent_type": "row_list",
            "entity": entity,
            "select": ["id"],
            "rank_within": {
                "within": [within],
                "order_by": [{"target": target, "direction": "desc"}],
                "limit": 1,
            },
        }

    assert _codes(registry, **rows("techs.pin")) == ["hidden_field"]
    assert _codes(registry, **rows("techs.name", target="techs.pin")) == ["hidden_field"]
    assert _codes(registry, **rows("jobs.status", entity="techs", target="name")) == [
        "one_to_many_join"
    ]
    assert _codes(registry, **rows("techs.name", target="nothing")) == ["unknown_field"]


def test_a_grouped_ranking_cannot_cross_a_one_to_many_link(registry: Registry) -> None:
    intent = {
        "intent_type": "grouped_summary",
        "entity": "customers",
        "group_by": [{"field": "region"}, {"field": "jobs.status"}],
        "metrics": [{"agg": "count", "alias": "n"}],
        "rank_within": {
            "within": ["region"],
            "order_by": [{"target": "n", "direction": "desc"}],
            "limit": 1,
        },
    }
    assert "fan_out" in _codes(registry, **intent)


def test_a_grouped_ranking_can_order_by_another_group(engine: Engine, registry: Registry) -> None:
    """Each region's latest month with work, ranked by the month group itself."""
    intent = {
        "intent_type": "grouped_summary",
        "entity": "jobs",
        "group_by": [{"field": "customers.region"}, {"field": "done", "grain": "month"}],
        "metrics": [JOBS],
        "rank_within": {
            "within": ["customers.region"],
            "order_by": [{"target": "done_month", "direction": "desc"}],
            "limit": 1,
        },
    }
    execution = _run(engine, registry, **intent)
    rows = [(region, str(month), n) for region, month, n in execution.result.rows]
    assert rows == [
        ("north", "2026-02-01", 2),
        ("south", "2026-03-01", 1),
        ("west", "2026-03-01", 2),
    ]
    assert not execution.tied_within_group


def test_a_row_list_ranking_by_a_computed_value_with_a_plain_limit(
    engine: Engine, registry: Registry
) -> None:
    intent = {
        "intent_type": "row_list",
        "entity": "jobs",
        "select": ["id", {"op": "subtract", "left": "amount", "right": "cost", "alias": "margin"}],
        "rank_within": {
            "within": ["customers.region"],
            "order_by": [{"target": "margin", "direction": "desc"}],
            "limit": 1,
        },
        "limit": 2,
    }
    rows = _rounded(_rows(engine, registry, **intent))
    # Kept per region: 102 (north, 50), 104 (south, 150), 106 (west, 0); the first two
    # in the defined order (region, then rank).
    assert rows == [(102, 50.0), (104, 150.0)]
    assert _codes(
        registry,
        **{**intent, "rank_within": {**intent["rank_within"], "within": ["customers.region"] * 2}},
    ) == ["rank_misuse"]


def test_a_hidden_key_still_keeps_two_groups_apart_without_being_returned(
    engine: Engine, registry: Registry
) -> None:
    customers = registry.entities["customers"]
    hidden_id = customers.fields["id"].model_copy(update={"hidden": True})
    fields = {**customers.fields, "id": hidden_id}
    entities = {**registry.entities, "customers": customers.model_copy(update={"fields": fields})}
    hidden = registry.model_copy(update={"entities": entities})
    intent = _by_region_customer(REVENUE, _share(), filters=DONE, rank_within=_top(1))
    execution = _run(engine, hidden, **intent)
    assert _rounded(execution.result.rows) == [
        ("north", "Acme", 150, round(150 / 340, 4)),
        ("south", "Dune", 200, 1.0),
        ("west", "Gale", 0, None),
    ]
    assert execution.tied_within_group


def test_a_name_grouped_beside_its_key_still_keeps_two_things_apart(
    engine: Engine, registry: Registry
) -> None:
    """f1: with techs.id grouped on its own, a window within techs.name is still taken
    per technician, so the two technicians named Ann stay two groups."""
    intent = {
        "intent_type": "grouped_summary",
        "entity": "jobs",
        "filters": DONE,
        "group_by": [{"field": "techs.name"}, {"field": "techs.id"}, {"field": "customers.region"}],
        "metrics": [
            JOBS,
            {"agg": "share", "of": "jobs", "within": ["techs.name"], "alias": "tech_part"},
        ],
        "rank_within": {
            "within": ["techs.name"],
            "order_by": [{"target": "jobs", "direction": "desc"}],
            "limit": 1,
        },
    }
    rows = _rounded(_rows(engine, registry, **intent))
    # Ann (1): north 1, west 1; Ann (3): north 1, south 1; Bo: north 2; Cy: west 1.
    assert rows == [
        ("Ann", 1, "north", 1, 0.5),
        ("Ann", 3, "north", 1, 0.5),
        ("Bo", 2, "north", 2, 1.0),
        ("Cy", 4, "west", 1, 1.0),
    ]
    by_id = {**intent, "rank_within": {**intent["rank_within"], "within": ["techs.id"]}}
    assert sorted(_rows(engine, registry, **by_id)) == sorted(_rows(engine, registry, **intent))
    every = {
        **intent,
        "group_by": [{"field": "techs.name"}, {"field": "techs.id"}],
        "rank_within": None,
    }
    assert _codes(registry, **every) == ["share_misuse"]


def test_a_row_list_ranking_without_a_key_is_the_same_in_any_stored_order(
    engine: Engine, registry: Registry
) -> None:
    """f2: with no key to order ties by, the selected values do; the latest visit of s1
    is a tie between notes a and b, and a is kept whichever was stored first."""

    def latest(entity: str) -> Execution:
        return _run(
            engine,
            registry,
            intent_type="row_list",
            entity=entity,
            select=["site", "note"],
            rank_within={
                "within": ["site"],
                "order_by": [{"target": "visited", "direction": "desc"}],
                "limit": 1,
            },
        )

    first, second = latest("visits_a"), latest("visits_b")
    assert first.result.rows == second.result.rows == [("s1", "a"), ("s2", "d")]
    assert first.tied_within_group
    assert second.tied_within_group


def test_a_ranking_over_two_fields_with_one_label_builds_and_runs(
    engine: Engine, registry: Registry
) -> None:
    """f3: a row list may select one field twice under one label; ranked, it still runs
    and returns both columns as the unranked list would."""
    intent: dict[str, Any] = {
        "intent_type": "row_list",
        "entity": "jobs",
        "select": ["id", "jobs.id"],
        "filters": DONE,
        "rank_within": {
            "within": ["customers.region"],
            "order_by": [{"target": "amount", "direction": "desc"}],
            "limit": 1,
        },
        "order_by": [{"target": "id", "direction": "asc"}],
        "limit": 5,
    }
    execution = _run(engine, registry, **intent)
    assert execution.result.columns == ["id", "id"]
    assert execution.result.rows == [(102, 102), (104, 104), (106, 106)]


def test_the_answer_says_which_cut_fell_inside_a_tie(engine: Engine, registry: Registry) -> None:
    """f4: the list's own limit and a group's cut are reported apart."""
    global_only = _by_region_customer(
        REVENUE,
        filters=DONE,
        rank_within=_top(2),
        order_by=[{"target": "revenue", "direction": "desc"}],
        limit=2,
    )
    execution = _run(engine, registry, **global_only)
    assert execution.result.rows == [("south", 4, "Dune", 200), ("north", 1, "Acme", 150)]
    assert execution.tied_at_cutoff is True
    assert execution.tied_within_group is False
    group_only = _run(
        engine, registry, **_by_region_customer(REVENUE, filters=DONE, rank_within=_top(1))
    )
    assert group_only.tied_at_cutoff is False
    assert group_only.tied_within_group is True


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
def test_a_keyless_ranking_compares_text_byte_by_byte(
    dialect: str, request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """x1: a case-blind column (SQLite's NOCASE) would call 'a' and 'A' equal and leave
    the pick to the stored order; byte order keeps 'A' on both engines, either way."""
    collate = " COLLATE NOCASE" if dialect == "sqlite" else ""
    statements = [
        f"CREATE TABLE {name} (site TEXT, visited DATE, note TEXT{collate})"
        for name in ("cased_a", "cased_b")
    ] + [
        "INSERT INTO cased_a VALUES ('s1', '2026-01-02', 'a'), ('s1', '2026-01-02', 'A')",
        "INSERT INTO cased_b VALUES ('s1', '2026-01-02', 'A'), ('s1', '2026-01-02', 'a')",
    ]
    fields = {
        "site": _text("site"),
        "visited": FieldDef(column="visited", type="date"),
        "note": _text("note"),
    }
    registry = Registry(
        schema_version=1,
        draft=False,
        entities={name: EntityDef(table=name, fields=fields) for name in ("cased_a", "cased_b")},
        relationships=[],
    )

    def latest(engine: Engine, entity: str) -> Execution:
        return _run(
            engine,
            registry,
            intent_type="row_list",
            entity=entity,
            select=["site", "note"],
            rank_within={
                "within": ["site"],
                "order_by": [{"target": "visited", "direction": "desc"}],
                "limit": 1,
            },
        )

    if dialect == "sqlite":
        path = tmp_path_factory.mktemp("cased") / "cased.sqlite"
        context = sqlite_db(path, statements)
    else:
        context = pg_db(request.getfixturevalue("pg_owner"), "askwell_test_cased", statements)
    with context as engine:
        for entity in ("cased_a", "cased_b"):
            execution = latest(engine, entity)
            assert execution.result.rows == [("s1", "A")]
            assert execution.tied_within_group
