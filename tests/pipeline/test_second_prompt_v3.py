from __future__ import annotations

import pytest

from askwell.core import intent_v4
from askwell.core.features import ALL
from askwell.pipeline.prompt import (
    SECOND_EXAMPLES,
    SECOND_PROMPT_VERSION,
    second_system_prompt,
    system_prompt,
)
from askwell.pipeline.service import SecondPassIntent


def test_statistics_are_taught_only_in_second_prompt_v3() -> None:
    assert SECOND_PROMPT_VERSION == "interpret-second-v3"
    first = system_prompt(ALL)
    second = second_system_prompt(ALL)
    for phrase in ('"agg": "percentile"', "grouped_summary with per"):
        assert phrase in second
        assert phrase not in first
    assert "refuse median by a group or calendar period" in first
    assert "refuse median by a group or calendar period" not in second
    assert "percentile" in SecondPassIntent.model_json_schema()["$defs"]["Metric"]["properties"]
    assert "percentile" not in intent_v4.Intent.model_json_schema()["$defs"]["Metric"]["properties"]


@pytest.mark.parametrize(
    ("off", "slot", "refusal"),
    [
        ("grouped_stats", '"agg": "percentile"', "refuse median by a group or calendar period"),
        ("per_group", "grouped_summary with per", "grouping the results of per"),
        ("two_step", "grouped_summary with per", "aggregating in two steps over groups"),
    ],
)
def test_the_second_prompt_honors_statistic_and_grouping_switches(
    off: str, slot: str, refusal: str
) -> None:
    second = second_system_prompt(ALL - {off})
    assert slot not in second
    assert refusal in second


def test_the_second_prompt_has_a_fill_for_each_capability_and_refuses_each_boundary() -> None:
    new = [
        (q, intent)
        for switches, q, intent in SECOND_EXAMPLES
        if {"grouped_stats", "per_group"}.intersection(switches)
    ]
    fills = [intent for _, intent in new if intent["intent_type"] == "grouped_summary"]
    assert len(fills) == 2
    for intent in fills:
        SecondPassIntent.model_validate(intent)
    reasons = [
        intent["unanswerable_reason"] for _, intent in new if "unanswerable_reason" in intent
    ]
    for phrase in ("percentile of percentiles", "can vary", "another per", "a limit inside per"):
        assert sum(phrase in reason for reason in reasons) == 1
