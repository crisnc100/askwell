"""A visitor switches tables and fields off for one demo ask (askwell/core/hiding.py).
What is off never reaches the model or the SQL, and one visitor's choice never changes
another visitor's ask."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from askwell.api import create_app
from askwell.config import Settings
from askwell.core import hiding
from askwell.core.audit import ask_log
from askwell.core.intent import Intent
from askwell.core.registry import TEMPORAL_TYPES, Registry, load_registry
from askwell.core.sqlbuild import build, compile_sql
from askwell.core.validate import validate
from askwell.pipeline.prompt import first_messages, registry_view, second_messages
from askwell.pipeline.service import SchemaConfig
from tests.core.conftest import FIELDSERVICE_REGISTRY, NOW
from tests.pipeline.conftest import scripted_service

REGISTRY = load_registry(FIELDSERVICE_REGISTRY)
LOCKED = hiding.locked_fields(REGISTRY)
SWITCHABLE = [
    (slug, name)
    for slug, entity in REGISTRY.entities.items()
    for name, fdef in entity.fields.items()
    if (slug, name) not in LOCKED and not fdef.hidden
]
UNPAID = {
    "intent_type": "summary",
    "entity": "invoices",
    "metrics": [{"agg": "count"}],
    "filters": [{"field": "status", "op": "eq", "value": "unpaid"}],
}


def _prompt(registry: Registry, settings: Settings) -> tuple[str, str]:
    """Every system message an ask can send, and the registry part of them."""
    view = registry_view(registry, NOW, settings.prompt_budget_chars, "UTC", settings.features)
    first = first_messages(view, "q")[0].content
    second = second_messages(view, "q")[0].content
    return first + "\n" + second, view.text


def _sql(registry: Registry, intent: dict[str, Any]) -> str | None:
    result = validate(Intent.model_validate(intent), registry, now=NOW)
    if result.plan is None:
        return None
    return compile_sql(build(result.plan), "postgresql")[0]


def _neighbours(slug: str) -> list[str]:
    """Tables with a link to `slug`, which can name its fields across the link."""
    return [r.from_entity for r in REGISTRY.relationships if r.to_entity == slug]


def _slots(slug: str, name: str) -> list[dict[str, Any]]:
    """Every place a form can name the field `slug.name`."""
    entity = REGISTRY.entities[slug]
    key = entity.primary_key[0]
    ftype = entity.fields[name].type
    count = {"agg": "count", "alias": "n"}
    intents: list[dict[str, Any]] = [
        {"intent_type": "row_list", "entity": slug, "select": [name]},
        {
            "intent_type": "row_list",
            "entity": slug,
            "select": [key],
            "filters": [{"field": name, "op": "is_null"}],
        },
        {
            "intent_type": "summary",
            "entity": slug,
            "metrics": [{"agg": "count_distinct", "field": name, "alias": "n"}],
        },
        {
            "intent_type": "summary",
            "entity": slug,
            "metrics": [{**count, "where": [{"field": name, "op": "is_null"}]}],
        },
        {
            "intent_type": "grouped_summary",
            "entity": slug,
            "group_by": [{"field": name}],
            "metrics": [count],
        },
        {
            "intent_type": "row_list",
            "entity": slug,
            "select": [key],
            "order_by": [{"target": name}],
        },
    ]
    for other in _neighbours(slug):
        intents.append({"intent_type": "row_list", "entity": other, "select": [f"{slug}.{name}"]})
    if ftype in TEMPORAL_TYPES:
        intents.append(
            {
                "intent_type": "summary",
                "entity": slug,
                "metrics": [count],
                "date_range": {"field": name, "relative": "last_month"},
            }
        )
        intents.append(
            {
                "intent_type": "date_series",
                "entity": slug,
                "grain": "month",
                "series": [{"metric": {"agg": "count"}, "date_field": name, "alias": "n"}],
            }
        )
    if ftype in ("integer", "number"):
        intents.append(
            {"intent_type": "summary", "entity": slug, "metrics": [{"agg": "max", "field": name}]}
        )
    return intents


def _reaching(slug: str, hidden: str) -> list[dict[str, Any]]:
    """Forms that read the table `slug` without naming the hidden field: every visible
    field, a count, its rows grouped by their label or key, and its fields seen from
    each linked table."""
    entity = REGISTRY.entities[slug]
    shown = [n for n, f in entity.fields.items() if not f.hidden and n != hidden]
    intents: list[dict[str, Any]] = [
        {"intent_type": "row_list", "entity": slug, "select": shown},
        {"intent_type": "summary", "entity": slug, "metrics": [{"agg": "count"}]},
    ]
    for other in _neighbours(slug):
        intents.append(
            {
                "intent_type": "grouped_summary",
                "entity": other,
                "group_by": [{"field": f"{slug}.{entity.primary_key[0]}"}],
                "metrics": [{"agg": "count", "alias": "n"}],
            }
        )
    return intents


@pytest.mark.parametrize(("slug", "name"), SWITCHABLE, ids=[f"{s}.{n}" for s, n in SWITCHABLE])
def test_a_hidden_field_is_refused_in_every_slot_and_never_in_the_sql(slug: str, name: str) -> None:
    reduced = hiding.reduce(REGISTRY, [f"{slug}.{name}"])
    column = REGISTRY.entities[slug].fields[name].column
    for intent in _slots(slug, name):
        full = validate(Intent.model_validate(intent), REGISTRY, now=NOW)
        assert full.ok, (intent, full.codes)
        result = validate(Intent.model_validate(intent), reduced, now=NOW)
        assert result.plan is None, intent
        assert "hidden_field" in result.codes, (intent, result.codes)
    for intent in _reaching(slug, name):
        sql = _sql(reduced, intent)
        assert sql is not None, intent
        aliases = re.findall(rf"\b(t\d+)\.{column}\b", sql)
        tables = {alias: table for table, alias in re.findall(r"\b(\w+) AS (t\d+)\b", sql)}
        assert all(tables[a] != REGISTRY.entities[slug].table for a in aliases), (intent, sql)


@pytest.mark.parametrize("slug", list(REGISTRY.entities))
def test_a_hidden_table_appears_nowhere_in_the_prompt_or_sql(slug: str, settings: Settings) -> None:
    reduced = hiding.reduce(REGISTRY, [slug])
    prompt, view = _prompt(reduced, settings)
    assert slug not in reduced.entities
    assert not re.search(rf"^## {slug}\b", view, re.MULTILINE)
    # As a name the form could use: a table, a field across a link, or a link's end.
    assert not re.search(rf"(?<![\w@]){slug}[.@]", prompt)
    # Anywhere else the word stands, it is the instructions' own wording or another
    # table's description ("parts used"), not this table. Both messages carry the view.
    static = prompt.replace(view, "")
    free_text = " ".join(
        [e.description + " " + " ".join(e.aliases) for e in reduced.entities.values()]
        + [
            f.description + " " + " ".join(f.aliases)
            for e in reduced.entities.values()
            for f in e.fields.values()
        ]
    )
    word = re.compile(rf"\b{slug}\b")
    assert len(word.findall(prompt)) <= len(word.findall(static)) + 2 * len(word.findall(free_text))
    table = REGISTRY.entities[slug].table
    for other in reduced.entities:
        for intent in (
            {"intent_type": "summary", "entity": other, "metrics": [{"agg": "count"}]},
            {"intent_type": "row_list", "entity": other, "select": [f"{slug}.id"]},
            {"intent_type": "row_list", "entity": other, "filters": [{"has": slug}]},
        ):
            sql = _sql(reduced, intent)
            assert sql is None or not re.search(rf"\b{table}\b", sql), (intent, sql)
    assert (
        _sql(reduced, {"intent_type": "summary", "entity": slug, "metrics": [{"agg": "count"}]})
        is None
    )


def test_the_shared_registry_is_never_changed() -> None:
    before = REGISTRY.model_dump()
    names = [f"{s}.{n}" for s, n in SWITCHABLE] + ["parts"]
    reduced = hiding.reduce(REGISTRY, names)
    assert REGISTRY.model_dump() == before
    assert reduced is not REGISTRY
    assert all(reduced.entities[s].fields[n].hidden for s, n in SWITCHABLE if s != "parts")


def test_a_hidden_label_or_category_field_leaves_a_valid_registry() -> None:
    reduced = hiding.reduce(REGISTRY, ["customers.name", "invoices.status"])
    assert reduced.entities["customers"].label is None
    status = reduced.entities["invoices"].fields["status"]
    assert (status.categorical, status.allowed_values, status.value_aliases) == (False, [], {})
    assert REGISTRY.entities["customers"].label == "name"
    assert REGISTRY.entities["invoices"].fields["status"].allowed_values


def test_a_hidden_table_takes_every_link_touching_it() -> None:
    reduced = hiding.reduce(REGISTRY, ["sites"])
    assert all("sites" not in (r.from_entity, r.to_entity) for r in reduced.relationships)
    assert len(reduced.relationships) == len(REGISTRY.relationships) - 2
    # Work orders reached customers only through sites.
    assert (
        _sql(
            reduced,
            {"intent_type": "row_list", "entity": "work_orders", "select": ["customers.name"]},
        )
        is None
    )


def test_a_table_on_with_every_field_off_still_counts_rows() -> None:
    names = [f"parts.{n}" for s, n in SWITCHABLE if s == "parts"]
    reduced = hiding.reduce(REGISTRY, names)
    assert _sql(
        reduced, {"intent_type": "summary", "entity": "parts", "metrics": [{"agg": "count"}]}
    )


# The API: bounds, refusals and the echo.


@pytest.fixture
def client_and_rows(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
) -> Any:
    def make(answers: list[dict[str, Any] | str]) -> tuple[TestClient, Any, Any]:
        service, gateway = scripted_service(settings, fieldservice_config, answers, audit_engine)

        def rows() -> list[dict[str, Any]]:
            with audit_engine.connect() as conn:
                return [dict(r) for r in conn.execute(select(ask_log)).mappings()]

        return TestClient(create_app(service)), gateway, rows

    return make


def _ask(client: TestClient, question: str, hidden: Any = None) -> Any:
    body: dict[str, Any] = {"schema_id": "fieldservice", "question": question}
    if hidden is not None:
        body["hidden"] = hidden
    return client.post("/ask", json=body)


def test_no_bleed_between_visitors(client_and_rows: Any) -> None:
    hidden_answer = {"intent_type": "unanswerable", "unanswerable_reason": "status is hidden"}
    client, gateway, _ = client_and_rows([UNPAID, hidden_answer, UNPAID])
    with client:
        plain = _ask(client, "How many invoices are still unpaid?")
        hid = _ask(client, "How many invoices are still unpaid?", ["invoices.status", "parts"])
        again = _ask(client, "How many invoices are still unpaid?")
    assert plain.status_code == hid.status_code == again.status_code == 200
    systems = [call[0].content for call in gateway.calls]
    assert systems[0] == systems[2]
    assert systems[1] != systems[0]
    assert "unpaid" not in systems[1]
    assert "## parts" not in systems[1]
    assert "hidden" not in plain.json()
    assert "hidden" not in again.json()
    assert plain.json()["rows"] == again.json()["rows"]


def test_the_applied_list_is_audited_and_echoed(client_and_rows: Any) -> None:
    client, _, rows = client_and_rows([UNPAID] * 8)
    with client:
        plain = _ask(client, "How many unpaid invoices?")
        response = _ask(client, "How many unpaid invoices?", ["invoices.status"])
    answer = response.json()
    assert plain.json()["sql"] is not None
    assert response.status_code == 200
    assert answer["hidden"] == ["invoices.status"]
    assert answer["sql"] is None
    assert answer["refusal"]
    assert any(
        issue["code"] == "hidden_field"
        for attempt in answer["validation"]["attempts"]
        for issue in attempt["issues"]
    )
    logged = rows()
    assert len(logged) == 2
    assert "hidden" not in json.loads(logged[0]["validation"])
    assert json.loads(logged[1]["validation"])["hidden"] == ["invoices.status"]


def test_an_answered_ask_with_something_hidden_is_audited_with_the_list(
    client_and_rows: Any,
) -> None:
    client, _, rows = client_and_rows([UNPAID])
    with client:
        response = _ask(client, "How many unpaid invoices?", ["customers.region", "parts"])
    assert response.status_code == 200
    assert response.json()["sql"] is not None
    assert response.json()["hidden"] == ["customers.region", "parts"]
    [row] = rows()
    assert row["outcome"] == "answered"
    assert json.loads(row["validation"])["hidden"] == ["customers.region", "parts"]


@pytest.mark.parametrize(
    "hidden",
    [
        ["invoices.status", "invoices.status"],
        ["nope"],
        ["invoices.nope"],
        ["invoices.id"],
        ["work_orders.site_id"],
        ["sites.customer_id"],
        ["users.email"],
        ["users.password_hash"],
        ["Invoices"],
        ["invoices.status.x"],
        ["invoices status"],
        ["x" * 130],
        [f"t{i}" for i in range(65)],
        "invoices",
        [1],
    ],
)
def test_a_bad_hidden_list_is_refused_before_any_model_call(
    client_and_rows: Any, hidden: Any
) -> None:
    client, gateway, rows = client_and_rows([UNPAID])
    with client:
        response = _ask(client, "How many unpaid invoices?", hidden)
    assert response.status_code == 422, response.text
    assert gateway.calls == []
    assert rows() == []


def test_every_locked_field_is_refused(client_and_rows: Any) -> None:
    assert len(LOCKED) == 14
    client, gateway, _ = client_and_rows([])
    with client:
        for table, field in sorted(LOCKED):
            assert _ask(client, "q", [f"{table}.{field}"]).status_code == 422
    assert gateway.calls == []


def test_an_empty_list_asks_exactly_as_no_list(client_and_rows: Any) -> None:
    client, gateway, rows = client_and_rows([UNPAID, UNPAID])
    with client:
        omitted = _ask(client, "How many unpaid invoices?")
        empty = _ask(client, "How many unpaid invoices?", [])
    assert gateway.calls[0] == gateway.calls[1]
    assert "hidden" not in empty.json()
    assert omitted.json()["rows"] == empty.json()["rows"]
    assert all("hidden" not in json.loads(r["validation"]) for r in rows())


def test_the_service_checks_the_list_itself(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    service, gateway = scripted_service(settings, fieldservice_config, [UNPAID], audit_engine)
    with pytest.raises(hiding.HiddenNameError):
        service.ask("fieldservice", "q", hidden=["invoices.id"])
    assert gateway.calls == []
