"""The second prompt teaches a share of a group's total and the top
rows within each group, one example and one refusal each, and its made-up agents are
grouped and listed by name. The first prompt does not change."""

from __future__ import annotations

import json

import pytest

from askwell.core import intent_v4
from askwell.core.features import ALL
from askwell.pipeline.prompt import (
    EXAMPLES,
    SECOND_EXAMPLES,
    SECOND_PROMPT_VERSION,
    second_system_prompt,
    system_prompt,
)
from askwell.pipeline.service import SecondPassIntent

RANKS_OUT = "window functions (running totals, ranks within groups)"


def test_the_second_prompt_version_is_v3() -> None:
    assert SECOND_PROMPT_VERSION == "interpret-second-v3"


def test_the_new_slots_are_taught_in_the_second_prompt_only() -> None:
    first = system_prompt(ALL)
    second = second_system_prompt(ALL)
    for slot in ('"agg": "share"', '"rank_within": {'):
        assert slot in second
        assert slot not in first
    assert RANKS_OUT in first
    assert RANKS_OUT not in second
    assert "and running totals, and aggregation deeper than two steps" in second
    assert "percentiles other than the median" not in second


@pytest.mark.parametrize(
    ("off", "phrase", "slot"),
    [
        ("share", "a share of a larger group's total", '"agg": "share"'),
        ("rank_within", "top rows within each group", '"rank_within": {'),
    ],
)
def test_a_window_slot_switched_off_is_out_of_reach(off: str, phrase: str, slot: str) -> None:
    second = second_system_prompt(ALL - {off})
    assert phrase in second
    assert slot not in second
    assert phrase not in second_system_prompt(ALL)


def test_with_ranks_off_the_second_prompt_keeps_the_first_prompts_window_line() -> None:
    assert RANKS_OUT in second_system_prompt(ALL - {"rank_within"})


def test_each_window_slot_has_one_example_and_one_refusal() -> None:
    for slot in ("share", "rank_within"):
        kinds = [intent["intent_type"] for need, _, intent in SECOND_EXAMPLES if slot in need]
        assert sorted(kinds) == ["grouped_summary", "unanswerable"]


def test_the_second_prompt_groups_and_lists_agents_by_name() -> None:
    second = second_system_prompt(ALL)
    assert "agents with name, team, rate and cost_rate" in second
    answers = [json.loads(line[3:]) for line in second.splitlines() if line.startswith("A: ")]
    for answer in answers:
        if answer.get("entity") == "agents":
            assert "id" not in answer.get("select", [])
            assert {"field": "id"} not in answer.get("group_by", [])
    has = next(q for need, q, _ in EXAMPLES if need == ("has",))
    assert f"Q: {has}" in second
    # The first prompt's example is unchanged.
    assert '"select": ["id", "team"]' in system_prompt(ALL)


def test_the_second_pass_schema_carries_the_window_slots() -> None:
    schema = SecondPassIntent.model_json_schema()
    assert "rank_within" in schema["properties"]
    assert {"of", "within"} <= set(schema["$defs"]["Metric"]["properties"])
    first = intent_v4.Intent.model_json_schema()
    assert "rank_within" not in first["properties"]
    assert "share" not in first["$defs"]["Metric"]["properties"]["agg"]["enum"]
    assert "share" in schema["$defs"]["Metric"]["properties"]["agg"]["enum"]
