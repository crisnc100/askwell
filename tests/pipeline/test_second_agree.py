"""Two second-pass fills must agree (`second_agree`, on with `second_pass`): Askwell
answers only when both validate and return exactly the same rows; otherwise the first
pass's refusal stands, and the user is never asked to choose."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from askwell.config import Settings
from askwell.llm.budget import BudgetGuard
from askwell.llm.errors import BudgetExceededError
from askwell.pipeline.prompt import SECOND_PROMPT_VERSION
from askwell.pipeline.service import SchemaConfig
from tests.pipeline.test_second_pass import (
    COUNT_CUSTOMERS,
    FIRST_REASON,
    INVALID,
    REFUSE,
    REFUSE_AGAIN,
    SITES_PER_CUSTOMER,
    PassGateway,
    _audit,
    _live,
    _service,
)

QUESTION = "Sites per customer, with none as zero"
SAME_ROWS_OTHER_ALIAS = {
    **SITES_PER_CUSTOMER,
    "metrics": [{"agg": "count", "related": "sites", "alias": "site_count"}],
}
WAREHOUSE_SITES = {
    **SITES_PER_CUSTOMER,
    "metrics": [
        {
            "agg": "count",
            "related": "sites",
            "where": [{"field": "site_type", "op": "eq", "value": "warehouse"}],
            "alias": "sites",
        }
    ],
}

Answer = dict[str, Any] | str


class TwoFillGateway(PassGateway):
    """First-pass answers from one queue; each second-pass fill from its own queue."""

    def __init__(self, first: list[Answer], fill1: list[Answer], fill2: list[Answer]) -> None:
        super().__init__(first, [])
        self.second = {1: list(fill1), 2: list(fill2)}

    def _next(self, which: str, fill: int) -> Answer:
        return self.queues["first"].pop(0) if which == "first" else self.second[fill].pop(0)

    def second_fills(self) -> list[int]:
        return sorted(call["fill"] for call in self.calls if call["pass"] == "second")


def _on(settings: Settings, on: str = "second_pass") -> Settings:
    settings = settings.model_copy(update={"features_on": on})
    assert {"second_pass", "second_agree"} <= settings.features
    return settings


def test_two_fills_that_agree_answer(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    gateway = TwoFillGateway([REFUSE], [SITES_PER_CUSTOMER], [SAME_ROWS_OTHER_ALIAS])
    result = _service(_on(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", QUESTION
    )
    assert result.refusal is None
    assert result.intent == SITES_PER_CUSTOMER
    assert result.columns == ["id", "name", "sites"]
    assert result.rows
    assert result.cost_usd == pytest.approx(0.003)
    assert gateway.second_fills() == [1, 2]
    second = [call for call in gateway.calls if call["pass"] == "second"]
    assert {call["prompt_version"] for call in second} == {SECOND_PROMPT_VERSION}
    assert {call["max_tokens"] for call in second} == {settings.second_pass_max_tokens}
    assert result.validation["ok"] is True
    assert result.validation["first_pass"]["ok"] is False
    assert [fill["ok"] for fill in result.validation["fills"]] == [True, True]
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "answered"
    assert row["cost_usd"] == pytest.approx(0.003)
    assert row["sql"] == result.sql


@pytest.mark.parametrize("second_ids", [[1, 2], [1, 3]], ids=["same_rows", "different_rows"])
def test_second_agreement_with_only_one_ordered_fill(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    second_ids: list[int],
) -> None:
    fill = {"intent_type": "row_list", "entity": "customers", "select": ["id"]}
    ordered = {
        **fill,
        "filters": [{"field": "id", "op": "in", "values": [1, 2]}],
        "order_by": [{"target": "id", "direction": "desc"}],
    }
    unordered = {**fill, "filters": [{"field": "id", "op": "in", "values": second_ids}]}
    gateway = TwoFillGateway([REFUSE], [ordered], [unordered])
    result = _service(_on(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "List customer IDs 1 and 2."
    )
    assert gateway.second_fills() == [1, 2]
    assert result.clarification is None
    if second_ids == [1, 2]:
        assert result.refusal is None
        assert result.rows == [[2], [1]]
    else:
        assert result.refusal == FIRST_REASON
        assert result.validation["second_pass"]["disagreed"] is True


@pytest.mark.parametrize(
    ("fill1", "fill2", "mark"),
    [
        ([SITES_PER_CUSTOMER], [WAREHOUSE_SITES], "disagreed"),
        ([SITES_PER_CUSTOMER], [REFUSE_AGAIN], None),
        ([INVALID, INVALID], [SITES_PER_CUSTOMER], None),
        ([REFUSE_AGAIN], [REFUSE_AGAIN], None),
    ],
    ids=["different_rows", "one_refuses", "one_invalid_after_retry", "both_refuse"],
)
def test_anything_short_of_agreement_leaves_the_first_reason(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    fill1: list[Answer],
    fill2: list[Answer],
    mark: str | None,
) -> None:
    gateway = TwoFillGateway([REFUSE], fill1, fill2)
    result = _service(_on(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", QUESTION
    )
    assert result.refusal == FIRST_REASON
    assert result.rows == []
    assert result.clarification is None
    assert result.intent == REFUSE
    calls = 1 + len(fill1) + len(fill2)
    assert result.cost_usd == pytest.approx(0.001 * calls)
    second = result.validation["second_pass"]
    assert second["ok"] is False
    assert len(second["fills"]) == 2
    assert second.get("disagreed") is (True if mark == "disagreed" else None)
    assert result.validation["attempts"][-1]["intent"] == REFUSE
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "refused"
    assert row["cost_usd"] == pytest.approx(0.001 * calls)


def test_both_fills_count_against_the_ask_budget(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    calls: list[dict[str, Any]] = []
    roomy = _on(settings).model_copy(update={"ask_budget_usd": 0.5})
    answers = [REFUSE, SITES_PER_CUSTOMER, SITES_PER_CUSTOMER]
    service = _service(roomy, fieldservice_config, _live(calls, answers), audit_engine)
    result = service.ask("fieldservice", QUESTION)
    assert result.refusal is None
    assert len(calls) == 3
    assert result.cost_usd == pytest.approx(0.012)

    # Room for the first pass and one second fill, not two: the second fill is stopped,
    # so the fills cannot agree and the first pass's reason stands.
    calls.clear()
    probe = _service(roomy, fieldservice_config, _live(calls, answers), None)
    probe.ask("fieldservice", QUESTION)
    # After the first call is charged its 0.004, one fill's worst case fits and a second
    # does not, whether the other fill is still reserved or already charged.
    limit = 0.004 + _worst(calls[1]) + 0.001
    assert _worst(calls[0]) <= limit < 0.008 + _worst(calls[1])
    calls.clear()
    tight = _on(settings).model_copy(update={"ask_budget_usd": limit})
    service = _service(tight, fieldservice_config, _live(calls, answers), audit_engine)
    result = service.ask("fieldservice", QUESTION)
    assert len(calls) == 2
    assert result.cost_usd == pytest.approx(0.008)
    assert result.refusal == FIRST_REASON
    assert result.validation["second_pass"]["stopped"] == "this question hit the spending limit"

    # In the eval, one guard spans the run and a budget stop ends it.
    calls.clear()
    gateway = _live(calls, answers, guard=BudgetGuard(limit))
    eval_service = _service(_on(settings), fieldservice_config, gateway, None)
    eval_service.reset_budget_per_ask = False
    with pytest.raises(BudgetExceededError):
        eval_service.ask("fieldservice", QUESTION)


def _worst(call: dict[str, Any]) -> float:
    from askwell.llm.pricing import worst_case_cost
    from askwell.llm.replay import canonical_json
    from tests.pipeline.test_second_pass import PRICE

    size = len(canonical_json([m.model_dump() for m in call["messages"]]).encode())
    size += len(canonical_json(call["schema"]).encode())
    return worst_case_cost(PRICE, size, call["max_tokens"])


def test_with_agree_on_too_the_first_pass_fills_twice_and_so_does_the_second(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    class Fills(TwoFillGateway):
        def _next(self, which: str, fill: int) -> Answer:
            return REFUSE if which == "first" else self.second[fill].pop(0)

    gateway = Fills([], [SITES_PER_CUSTOMER], [SITES_PER_CUSTOMER])
    both = _on(settings, "agree,second_pass")
    result = _service(both, fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", QUESTION
    )
    assert result.refusal is None
    assert sorted(gateway.passes()) == ["first", "first", "second", "second"]
    assert gateway.second_fills() == [1, 2]
    assert result.cost_usd == pytest.approx(0.004)
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "answered"


def test_an_answering_first_pass_never_reaches_the_second_pass(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    gateway = TwoFillGateway([COUNT_CUSTOMERS], [SITES_PER_CUSTOMER], [SITES_PER_CUSTOMER])
    result = _service(_on(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "How many customers?"
    )
    assert result.refusal is None
    assert gateway.passes() == ["first"]
