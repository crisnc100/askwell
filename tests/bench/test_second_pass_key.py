"""An eval checkpoint with the second pass on is never reused for a run with it off, or
with a different set of its slots or a different second prompt."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from askwell.bench.items import EvalItem
from askwell.bench.run import Task, second_pass_for
from askwell.bench.systems import AskwellSystem
from askwell.core.features import DEFAULT
from askwell.pipeline.prompt import SECOND_PROMPT_VERSION
from askwell.pipeline.service import AskResult

ITEM = EvalItem("fs-x", "fieldservice", "in_schema", "q", "SELECT 1", False, "easy")


def test_the_second_pass_is_in_the_checkpoint_key_only_when_on() -> None:
    assert second_pass_for(DEFAULT) == ""
    on = DEFAULT | {"second_pass"}
    assert second_pass_for(on) == (
        f"{SECOND_PROMPT_VERSION}:"
        "computed3,grouped_stats,keep_zero,metric_math,per_group,rank_within,second_agree,share"
    )
    assert second_pass_for(on - {"keep_zero", "second_agree"}) == (
        f"{SECOND_PROMPT_VERSION}:computed3,grouped_stats,metric_math,per_group,rank_within,share"
    )

    base = Task("fieldservice", "m", 1, "ledgerline", ITEM, "p", "r")
    assert "|second=" not in base.key
    keys = {
        base.key,
        replace(base, second=second_pass_for(on)).key,
        *(
            replace(base, second=second_pass_for(on - {slot})).key
            for slot in ("computed3", "second_agree", "grouped_stats", "per_group")
        ),
        replace(
            base, second=second_pass_for(on).replace(SECOND_PROMPT_VERSION, "interpret-second-v2")
        ).key,
    }
    assert len(keys) == 7


class _Service:
    """Stands in for the ask service: returns an answer with the given validation."""

    class gateway:  # noqa: N801
        mode = "replay"

    reset_budget_per_ask = True

    def __init__(self, validation: dict[str, Any]) -> None:
        self.validation = validation

    def ask(self, *_: Any, **__: Any) -> AskResult:
        return AskResult(
            trace_id="t",
            schema_id="fieldservice",
            question="q",
            intent=None,
            validation=self.validation,
            sql=None,
            params=None,
            columns=[],
            rows=[],
            truncated=False,
            refusal="no",
            cost_usd=0.0,
            model="m",
            provenance=None,
            prompt_truncation=[],
        )


def test_an_eval_record_says_whether_the_second_pass_ran_and_how_it_ended() -> None:
    def detail(validation: dict[str, Any]) -> dict[str, Any]:
        system = AskwellSystem(_Service(validation), "fieldservice")  # type: ignore[arg-type]
        return system.answer(ITEM, 1, None).detail

    plain = {"ok": False, "attempts": []}
    assert "second_pass" not in detail(plain)
    assert detail({**plain, "second_pass": plain})["second_pass"] == "refused"
    assert detail({**plain, "first_pass": plain})["second_pass"] == "answered"


def test_a_second_pass_whose_query_failed_is_recorded_as_failed() -> None:
    service = _Service({"ok": False, "attempts": [], "first_pass": {"ok": False}})
    service_refusal = "the query failed"
    system = AskwellSystem(service, "fieldservice")  # type: ignore[arg-type]
    original = service.ask

    def ask(*args: Any, **kwargs: Any) -> AskResult:
        result = original(*args, **kwargs)
        result.refusal = service_refusal
        return result

    service.ask = ask  # type: ignore[method-assign]
    answer = system.answer(ITEM, 1, None)
    assert answer.error == service_refusal
    assert answer.detail["second_pass"] == "failed"
