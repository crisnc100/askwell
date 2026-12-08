"""The eval record says why a second pass that ran did not answer: the model refused, a
fill was invalid (with its issue codes), the two fills disagreed, the query failed, or the
budget stopped it. Each case runs the real service with a fake model."""

from __future__ import annotations

from typing import Any

import pytest

from askwell.bench.items import EvalItem
from askwell.bench.systems import AskwellSystem
from askwell.config import Settings
from askwell.core import executor as executor_module
from askwell.core.executor import ExecutionError
from askwell.llm.errors import BudgetExceededError
from askwell.pipeline.service import QUERY_FAILED, SchemaConfig
from tests.pipeline.test_second_agree import WAREHOUSE_SITES, Answer, TwoFillGateway
from tests.pipeline.test_second_pass import (
    FIRST_REASON,
    INVALID,
    REFUSE,
    REFUSE_AGAIN,
    SITES_PER_CUSTOMER,
    PassGateway,
    _service,
)

ITEM = EvalItem("fs-x", "fieldservice", "in_schema", "q", "SELECT 1", False, "easy")
NOT_JSON = "not an intent at all"


def _answer(
    settings: Settings,
    config: dict[str, SchemaConfig],
    gateway: Any,
    *,
    one_fill: bool = False,
    api_budget: bool = False,
) -> Any:
    update = {"features_on": "second_pass"}
    if one_fill:
        update["features_off"] = "second_agree"
    service = _service(settings.model_copy(update=update), config, gateway, None)
    system = AskwellSystem(service, "fieldservice")
    # The eval turns a budget stop into a run abort; only the API's per-ask budget ends
    # one ask with a stop the record can carry.
    service.reset_budget_per_ask = api_budget
    return system.answer(ITEM, 1, None)


def _why(detail: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    return (
        detail["second_pass_reason"],
        detail["second_pass_fills"],
        detail["second_pass_issue_codes"],
    )


@pytest.mark.parametrize(
    ("fill1", "fill2", "why"),
    [
        ([REFUSE_AGAIN], [REFUSE_AGAIN], ("model_refused", ["refused", "refused"], [])),
        ([SITES_PER_CUSTOMER], [REFUSE_AGAIN], ("model_refused", ["valid", "refused"], [])),
        (
            [INVALID, INVALID],
            [SITES_PER_CUSTOMER],
            ("fill_invalid", ["invalid", "valid"], ["value_shape"]),
        ),
        (
            [SITES_PER_CUSTOMER],
            [NOT_JSON, NOT_JSON],
            ("fill_invalid", ["valid", "invalid"], ["parse_error"]),
        ),
        (
            [INVALID, INVALID],
            [REFUSE_AGAIN],
            ("model_refused", ["invalid", "refused"], ["value_shape"]),
        ),
        (
            [SITES_PER_CUSTOMER],
            [WAREHOUSE_SITES],
            ("fills_disagreed", ["valid", "valid"], []),
        ),
    ],
    ids=[
        "both_refuse",
        "one_refuses",
        "one_invalid",
        "one_unparseable",
        "refused_and_invalid",
        "disagree",
    ],
)
def test_two_fills_record_why_they_did_not_answer(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    fill1: list[Answer],
    fill2: list[Answer],
    why: tuple[str, list[str], list[str]],
) -> None:
    gateway = TwoFillGateway([REFUSE], fill1, fill2)
    answer = _answer(settings, fieldservice_config, gateway)
    assert answer.refused
    assert answer.detail["refusal"] == FIRST_REASON
    assert answer.detail["second_pass"] == "refused"
    assert _why(answer.detail) == why


@pytest.mark.parametrize(
    ("second", "why"),
    [
        ([REFUSE_AGAIN], ("model_refused", ["refused"], [])),
        ([INVALID, INVALID], ("fill_invalid", ["invalid"], ["value_shape"])),
    ],
    ids=["refuses", "invalid"],
)
def test_one_fill_records_why_it_did_not_answer(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    second: list[Answer],
    why: tuple[str, list[str], list[str]],
) -> None:
    gateway = PassGateway([REFUSE], second)
    answer = _answer(settings, fieldservice_config, gateway, one_fill=True)
    assert answer.detail["second_pass"] == "refused"
    assert _why(answer.detail) == why


def test_a_budget_stop_is_recorded(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig]
) -> None:
    class Stops(TwoFillGateway):
        def _next(self, which: str, fill: int) -> Answer:
            if which == "second" and fill == 2:
                raise BudgetExceededError(0.01, 0.01, 0.015)
            return super()._next(which, fill)

    gateway = Stops([REFUSE], [SITES_PER_CUSTOMER], [])
    answer = _answer(settings, fieldservice_config, gateway, api_budget=True)
    assert answer.detail["second_pass"] == "refused"
    assert _why(answer.detail) == ("budget_stopped", ["valid", "stopped"], [])


@pytest.mark.parametrize("one_fill", [False, True], ids=["two_fills", "one_fill"])
def test_a_failed_query_is_recorded(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    monkeypatch: pytest.MonkeyPatch,
    one_fill: bool,
) -> None:
    def fail(*_: Any, **__: Any) -> Any:
        raise ExecutionError("boom")

    monkeypatch.setattr(executor_module, "run", fail)
    if one_fill:
        gateway: Any = PassGateway([REFUSE], [SITES_PER_CUSTOMER])
    else:
        gateway = TwoFillGateway([REFUSE], [SITES_PER_CUSTOMER], [SITES_PER_CUSTOMER])
    answer = _answer(settings, fieldservice_config, gateway, one_fill=one_fill)
    assert answer.error == QUERY_FAILED
    assert answer.detail["second_pass"] == "failed"
    assert answer.detail["second_pass_reason"] == "query_failed"


def test_an_answer_or_no_second_pass_records_no_reason(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig]
) -> None:
    gateway = TwoFillGateway([REFUSE], [SITES_PER_CUSTOMER], [SITES_PER_CUSTOMER])
    answered = _answer(settings, fieldservice_config, gateway)
    assert answered.detail["second_pass"] == "answered"
    assert "second_pass_reason" not in answered.detail

    off = _service(settings, fieldservice_config, PassGateway([REFUSE]), None)
    plain = AskwellSystem(off, "fieldservice").answer(ITEM, 1, None)
    assert not {"second_pass", "second_pass_reason", "second_pass_fills"} & plain.detail.keys()
