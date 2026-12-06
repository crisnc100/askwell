"""A named link (`entity@link`) is accepted only when the registry shows that link to
the model; naming a hidden one is refused exactly as naming one that does not exist
(s1). The same hidden link still joins when the path needs no name."""

from __future__ import annotations

import json
from typing import Any

import pytest

from askwell.core.registry import Registry
from tests.core.test_second_pass_slots import _check, registry

__all__ = ["registry"]


@pytest.fixture
def hidden(registry: Registry) -> Registry:
    jobs = registry.entities["jobs"]
    fields = dict(jobs.fields)
    fields["helper_id"] = fields["helper_id"].model_copy(update={"hidden": True})
    entities = {**registry.entities, "jobs": jobs.model_copy(update={"fields": fields})}
    return registry.model_copy(update={"entities": entities})


def _named(intent: dict[str, Any], link: str) -> dict[str, Any]:
    named: dict[str, Any] = json.loads(json.dumps(intent).replace("LINK", link))
    return named


def _issues(registry: Registry, link: str, **intent: Any) -> list[tuple[str, str, str]]:
    result = _check(registry, **_named(intent, link))
    assert result.plan is None
    return [(i.code, i.location, i.message.replace(link, "LINK")) for i in result.issues]


FORMS: list[dict[str, Any]] = [
    {
        "intent_type": "grouped_summary",
        "entity": "techs",
        "group_by": [{"field": "name"}],
        "metrics": [{"agg": "count", "related": "jobs@LINK"}],
    },
    {
        "intent_type": "row_list",
        "entity": "techs",
        "select": ["name"],
        "filters": [{"has": "jobs@LINK"}],
    },
    {
        "intent_type": "row_list",
        "entity": "jobs",
        "select": ["id", "techs@LINK.name"],
    },
]


@pytest.mark.parametrize("intent", FORMS, ids=["related", "has", "field"])
def test_a_hidden_link_is_refused_as_an_unknown_one(
    hidden: Registry, intent: dict[str, Any]
) -> None:
    named = _issues(hidden, "helper_id", **intent)
    assert named == _issues(hidden, "no_such_link", **intent)
    assert named
    assert all("helper_id" not in message for _, _, message in named)


@pytest.mark.parametrize("intent", FORMS, ids=["related", "has", "field"])
def test_a_shown_link_still_names_its_path(registry: Registry, intent: dict[str, Any]) -> None:
    assert _check(registry, **_named(intent, "helper_id")).ok
