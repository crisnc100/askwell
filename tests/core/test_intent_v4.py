"""The first pass parses with the interpret-v4 form, whose JSON schema is part of every
recording's replay key: it must not change, and it must keep refusing the full form's
slots exactly as interpret-v4 did."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest
from pydantic import ValidationError

from askwell.core import intent_v4
from askwell.core.intent import Intent
from askwell.llm.replay import canonical_json

# The schema's hash when the full form was split off (v0.4 PR 3).
# pragma: allowlist nextline secret
V4_SCHEMA_SHA256 = "f44388a0e14f3ccbafef59780b1dad06dafd07ce5c3b867cba06cd43e9722135"


def test_the_interpret_v4_schema_is_unchanged() -> None:
    schema = canonical_json(intent_v4.Intent.model_json_schema())
    assert hashlib.sha256(schema.encode()).hexdigest() == V4_SCHEMA_SHA256
    assert intent_v4.Intent.model_json_schema()["title"] == "Intent"


@pytest.mark.parametrize(
    "metric",
    [
        {"agg": "count", "related": "sites"},
        {"agg": "calc", "op": "add", "left": "a", "right": "b"},
        {
            "agg": "sum",
            "field": {
                "op": "multiply",
                "left": "quantity",
                "right": {"op": "subtract", "left": "price", "right": "cost"},
            },
        },
    ],
)
def test_the_first_pass_form_rejects_every_new_slot(metric: dict[str, Any]) -> None:
    intent = {"intent_type": "summary", "entity": "x", "metrics": [metric]}
    with pytest.raises(ValidationError):
        intent_v4.Intent.model_validate(intent)
    Intent.model_validate(intent)


def test_to_form_keeps_every_interpret_v4_answer_as_it_was() -> None:
    answer = {
        "intent_type": "row_list",
        "entity": "work_orders",
        "select": ["id", {"op": "multiply", "left": "a", "right": "b", "alias": "ab"}],
        "filters": [
            {"field": "labor_hours", "op": "gt", "value": {"of": "avg"}},
            {"any_of": [{"field": "status", "op": "in", "values": ["open", 1, 2.5, True]}]},
            {
                "has": "invoices",
                "none": True,
                "where": [{"field": "amount", "op": "gt", "value": 1}],
            },
            {"field": {"days_between": ["opened_at", "now"]}, "op": "lt", "value": 3.0},
        ],
        "date_range": {"field": "opened_at", "relative": "last_n_days", "n": 7},
        "order_by": [{"target": "ab", "direction": "desc"}],
        "limit": 5,
    }
    first = intent_v4.Intent.model_validate(answer)
    form = intent_v4.to_form(first)
    assert type(form) is Intent
    assert form == Intent.model_validate(answer)
    assert form.model_dump(mode="json", exclude_defaults=True) == first.model_dump(
        mode="json", exclude_defaults=True
    )
