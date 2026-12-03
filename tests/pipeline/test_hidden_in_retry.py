"""The check's messages go back to the model on a retry, so they must never name a hidden
column. A link through a hidden column is still used for joins, but is never listed."""

from __future__ import annotations

from typing import Any

import pytest

from askwell.core.intent import Intent
from askwell.core.registry import EntityDef, FieldDef, Registry, Relationship
from askwell.core.validate import validate
from askwell.pipeline.prompt import first_messages, registry_view, retry_messages
from tests.core.conftest import NOW

HIDDEN = "secret_hub_id"


def _link(from_field: str) -> Relationship:
    return Relationship(
        from_entity="flights",
        from_field=from_field,
        to_entity="airports",
        to_field="id",
        source="declared",
    )


REGISTRY = Registry(
    schema_version=1,
    draft=False,
    entities={
        "airports": EntityDef(
            table="airports",
            primary_key=["id"],
            fields={
                "id": FieldDef(column="id", type="integer"),
                "city": FieldDef(column="city", type="text"),
            },
        ),
        "flights": EntityDef(
            table="flights",
            primary_key=["id"],
            fields={
                "id": FieldDef(column="id", type="integer"),
                "origin_id": FieldDef(column="origin_id", type="integer"),
                "dest_id": FieldDef(column="dest_id", type="integer"),
                HIDDEN: FieldDef(column=HIDDEN, type="integer", hidden=True),
            },
        ),
    },
    relationships=[_link("origin_id"), _link("dest_id"), _link(HIDDEN)],
)


CASES: list[tuple[str, dict[str, Any]]] = [
    (
        "ambiguous_path",
        {"intent_type": "row_list", "entity": "flights", "select": ["airports.city"]},
    ),
    (
        "unknown_link",
        {"intent_type": "row_list", "entity": "flights", "select": ["airports@nope.city"]},
    ),
    (
        "ambiguous_path",
        {
            "intent_type": "row_list",
            "entity": "airports",
            "select": ["city"],
            "filters": [{"has": "flights"}],
        },
    ),
]


@pytest.mark.parametrize(("code", "intent"), CASES)
def test_a_retry_never_names_a_hidden_column(code: str, intent: dict[str, Any]) -> None:
    result = validate(Intent.model_validate(intent), REGISTRY, now=NOW)
    assert result.codes == [code]
    # The shown links are still offered, so the message stays useful.
    assert "origin_id" in result.issues[0].message
    first = first_messages(registry_view(REGISTRY, NOW, 100_000), "q")
    sent = retry_messages(first, "{}", result.issues, None)
    assert all(HIDDEN not in message.content for message in sent)
