"""A condition on a field reached through a many-to-one link, inside a related total or
a has filter, gives the rows the same SQL gives with that link outer-joined: a related
row whose link is empty is kept, so "its helper's name is empty" holds for it (f1)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text

from askwell.core.registry import Registry
from tests.core.test_second_pass_slots import _per_customer, _rows, engine, registry

__all__ = ["engine", "registry"]

PER_CUSTOMER = (
    "SELECT c.id, c.name, (SELECT count(*) FROM jobs j JOIN sites s ON s.id = j.site_id "
    "LEFT JOIN techs h ON h.id = j.helper_id WHERE s.customer_id = c.id AND {cond}) "
    "FROM customers c ORDER BY c.id"
)
HAS = (
    "SELECT c.id FROM customers c WHERE EXISTS (SELECT 1 FROM jobs j "
    "JOIN sites s ON s.id = j.site_id LEFT JOIN techs h ON h.id = j.helper_id "
    "WHERE s.customer_id = c.id AND {cond}) ORDER BY c.id"
)
CASES = [
    ({"field": "techs@helper_id.name", "op": "is_null", "value": True}, "h.name IS NULL"),
    ({"field": "techs@helper_id.name", "op": "is_null", "value": False}, "h.name IS NOT NULL"),
    ({"field": "techs@helper_id.name", "op": "neq", "value": "Bo"}, "h.name <> 'Bo'"),
    ({"field": "techs@helper_id.name", "op": "eq", "value": "Ann"}, "h.name = 'Ann'"),
]


def _sql(engine: Engine, query: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(query))]


@pytest.mark.parametrize(("condition", "sql"), CASES)
def test_a_related_total_keeps_related_rows_whose_link_is_empty(
    engine: Engine, registry: Registry, condition: dict[str, Any], sql: str
) -> None:
    metric = {"agg": "count", "related": "jobs", "where": [condition], "alias": "n"}
    rows = _rows(engine, registry, **_per_customer(metric))
    assert rows == _sql(engine, PER_CUSTOMER.format(cond=sql))


def test_an_empty_link_counts_where_its_field_is_empty(engine: Engine, registry: Registry) -> None:
    metric = {"agg": "count", "related": "jobs", "where": [CASES[0][0]], "alias": "n"}
    rows = _rows(engine, registry, **_per_customer(metric))
    assert rows == [(1, "Acme", 1), (2, "Bolt", 2), (3, "Cora", 0), (4, "Dune", 0)]


@pytest.mark.parametrize(("condition", "sql"), CASES)
@pytest.mark.parametrize("none", [False, True])
def test_a_has_filter_keeps_related_rows_whose_link_is_empty(
    engine: Engine, registry: Registry, condition: dict[str, Any], sql: str, none: bool
) -> None:
    intent = {
        "intent_type": "row_list",
        "entity": "customers",
        "select": ["id"],
        "filters": [{"has": "jobs", "where": [condition], "none": none}],
    }
    query = HAS.format(cond=sql)
    if none:
        query = query.replace("WHERE EXISTS", "WHERE NOT EXISTS")
    assert _rows(engine, registry, **intent) == _sql(engine, query)
