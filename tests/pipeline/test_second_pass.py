"""The second pass (`second_pass` switch): routed only after a first-pass refusal, with
the full form, its own retry and more output tokens, inside the same per-ask budget and
kill switch. Off, an ask is exactly what it was. These tests run the second pass as one
fill (`second_agree` off); tests/pipeline/test_second_agree.py covers two."""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine, select, text

from askwell.config import Settings
from askwell.core import intent_v4
from askwell.core.audit import AuditLog, ask_log
from askwell.llm.budget import BudgetGuard
from askwell.llm.errors import BudgetExceededError, LiveAnswersOffError, ParseError
from askwell.llm.gateway import Gateway
from askwell.llm.pricing import ModelPrice, worst_case_cost
from askwell.llm.replay import canonical_json
from askwell.llm.types import ChatMessage, LLMResult, RawResponse
from askwell.pipeline.prompt import (
    PROMPT_VERSION,
    SECOND_PROMPT_VERSION,
    second_system_prompt,
    system_prompt,
)
from askwell.pipeline.service import AskService, SchemaConfig, SecondPassIntent

FIRST_REASON = "it needs customers with no sites, which a count of sites cannot show"
REFUSE = {"intent_type": "unanswerable", "unanswerable_reason": FIRST_REASON}
SECOND_REASON = "still not expressible"
REFUSE_AGAIN = {"intent_type": "unanswerable", "unanswerable_reason": SECOND_REASON}
INVALID = {"intent_type": "summary", "entity": "customers", "metrics": [{"agg": "sum"}]}
PRICE = ModelPrice(prompt_per_token=1e-6, completion_per_token=2e-6)
SITES_PER_CUSTOMER = {
    "intent_type": "grouped_summary",
    "entity": "customers",
    "group_by": [{"field": "name"}],
    "metrics": [{"agg": "count", "related": "sites", "alias": "sites"}],
}
COUNT_CUSTOMERS = {"intent_type": "summary", "entity": "customers", "metrics": [{"agg": "count"}]}


class PassGateway:
    """A gateway double that answers each pass from its own queue and parses each answer
    with the form the call asked for, as the real gateway does, so a first-pass answer
    that uses a new slot fails to parse."""

    mode = "replay"
    guard = None

    def __init__(
        self,
        first: list[dict[str, Any] | str],
        second: list[dict[str, Any] | str] | None = None,
        cost: float = 0.001,
    ) -> None:
        self.queues = {"first": list(first), "second": list(second or [])}
        self.calls: list[dict[str, Any]] = []
        self.cost = cost
        self._lock = threading.Lock()

    def complete(
        self,
        *,
        messages: list[ChatMessage],
        prompt_version: str,
        schema: type[BaseModel],
        **kwargs: Any,
    ) -> LLMResult[Any]:
        which = "second" if prompt_version.startswith(SECOND_PROMPT_VERSION) else "first"
        with self._lock:
            self.calls.append(
                {"pass": which, "prompt_version": prompt_version, "schema": schema, **kwargs}
                | {"messages": messages}
            )
            answer = self._next(which, kwargs.get("fill", 1))
        content = answer if isinstance(answer, str) else json.dumps(answer)
        raw = RawResponse(content=content, parsed=None, usage={}, model="test/double")
        try:
            value = schema.model_validate_json(content)
        except ValidationError as exc:
            err = ParseError("not an intent", content)
            err.cost_usd = self.cost
            raise err from exc
        return LLMResult[Any](
            value=value, raw=raw, cost_usd=self.cost, cost_source="replay", replayed=True, key="k"
        )

    def _next(self, which: str, fill: int) -> dict[str, Any] | str:
        return self.queues[which].pop(0)

    def passes(self) -> list[str]:
        return [call["pass"] for call in self.calls]


def _settings(settings: Settings, on: str = "second_pass") -> Settings:
    return settings.model_copy(update={"features_on": on, "features_off": "second_agree"})


def _service(
    settings: Settings,
    config: dict[str, SchemaConfig],
    gateway: Any,
    audit_engine: Engine | None,
) -> AskService:
    audit = AuditLog(audit_engine) if audit_engine is not None else None
    return AskService(settings, config, gateway, audit, model="test/double")


def _audit(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(ask_log)).mappings()]


def _sql(engine: Engine, query: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(query))]


def test_switched_off_a_refusal_makes_one_first_pass_call(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
) -> None:
    assert "second_pass" not in settings.features
    gateway = PassGateway([REFUSE], [SITES_PER_CUSTOMER])
    result = _service(settings, fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "Sites per customer, with none as zero"
    )
    assert result.refusal == FIRST_REASON
    assert gateway.passes() == ["first"]
    assert gateway.calls[0]["prompt_version"] == PROMPT_VERSION
    assert gateway.calls[0]["schema"] is intent_v4.Intent
    assert gateway.calls[0].get("max_tokens") is None
    assert set(result.validation) == {"ok", "attempts"}


def test_the_second_pass_answers_after_a_first_pass_refusal(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    sqlite_fieldservice: Engine,
) -> None:
    gateway = PassGateway([REFUSE], [SITES_PER_CUSTOMER])
    question = "Sites per customer, with none as zero"
    result = _service(_settings(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", question
    )
    assert result.refusal is None
    assert result.intent == SITES_PER_CUSTOMER
    expected = _sql(
        sqlite_fieldservice,
        "SELECT c.id, c.name, (SELECT count(*) FROM sites s WHERE s.customer_id = c.id) "
        "FROM customers c ORDER BY c.id",
    )
    assert [tuple(r) for r in result.rows] == expected
    assert result.cost_usd == pytest.approx(0.002)

    assert gateway.passes() == ["first", "second"]
    second = gateway.calls[1]
    assert second["prompt_version"] == SECOND_PROMPT_VERSION
    assert second["schema"] is SecondPassIntent
    assert second["max_tokens"] == settings.second_pass_max_tokens == 2048
    assert second["guard"] is gateway.calls[0]["guard"]
    assert second["context"]["pass"] == "second"
    system = second["messages"][0].content
    assert system.startswith(second_system_prompt(_settings(settings).features))
    assert second["messages"][1].content == question

    assert result.validation["ok"] is True
    assert result.validation["first_pass"]["ok"] is False
    assert result.validation["first_pass"]["attempts"][0]["intent"] == REFUSE
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "answered"
    assert row["cost_usd"] == pytest.approx(0.002)
    assert json.loads(row["validation"])["first_pass"]["ok"] is False


@pytest.mark.parametrize(
    "second",
    [[REFUSE_AGAIN], [INVALID, INVALID], ["not json", "not json"]],
    ids=["refuses", "invalid_twice", "unreadable_twice"],
)
def test_when_the_second_pass_fails_the_first_reason_stands(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    second: list[dict[str, Any] | str],
) -> None:
    gateway = PassGateway([REFUSE], second)
    result = _service(_settings(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "Sites per customer, with none as zero"
    )
    assert result.refusal == FIRST_REASON
    assert result.intent == REFUSE
    assert result.rows == []
    assert result.cost_usd == pytest.approx(0.001 * (1 + len(second)))
    assert result.validation["attempts"][-1]["intent"] == REFUSE
    assert len(result.validation["second_pass"]["attempts"]) == len(second)
    assert gateway.passes() == ["first", *["second"] * len(second)]
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "refused"
    assert row["cost_usd"] == pytest.approx(result.cost_usd)


def test_a_first_pass_with_no_valid_intent_after_its_retry_goes_to_the_second_pass(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    # A first-pass answer that uses a new slot does not parse with interpret-v4's form.
    gateway = PassGateway([SITES_PER_CUSTOMER, INVALID], [SITES_PER_CUSTOMER])
    result = _service(_settings(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "Sites per customer, with none as zero"
    )
    assert result.refusal is None
    first = result.validation["first_pass"]["attempts"]
    assert first[0]["parse_error"] == "not an intent"
    assert [i["code"] for i in first[1]["issues"]] == ["value_shape"]
    assert gateway.passes() == ["first", "first", "second"]


def test_an_answer_or_a_failed_query_never_reaches_the_second_pass(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    gateway = PassGateway([COUNT_CUSTOMERS], [SITES_PER_CUSTOMER])
    result = _service(_settings(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "How many customers?"
    )
    assert result.refusal is None
    assert gateway.passes() == ["first"]
    assert "first_pass" not in result.validation


def test_a_later_trial_has_its_own_second_pass_version(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    gateway = PassGateway([REFUSE], [REFUSE_AGAIN])
    _service(_settings(settings), fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "Sites per customer", trial=2
    )
    versions = [call["prompt_version"] for call in gateway.calls]
    assert versions == [f"{PROMPT_VERSION}+trial2", f"{SECOND_PROMPT_VERSION}+trial2"]


def _live(calls: list[dict[str, Any]], answers: list[dict[str, Any]], **gateway: Any) -> Gateway:
    lock = threading.Lock()

    def transport(**kwargs: Any) -> RawResponse:
        with lock:
            calls.append(kwargs)
            answer = answers[len(calls) - 1]
        return RawResponse(
            content=json.dumps(answer),
            parsed=answer,
            usage={"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.004},
            model="test/model",
        )

    options: dict[str, Any] = {"guard": BudgetGuard(1.0), "max_tokens": 100} | gateway
    return Gateway(
        mode="live",
        store=None,
        transport=transport,
        price_lookup=lambda _m: PRICE,
        **options,
    )


def test_both_passes_count_against_one_ask_budget(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    calls: list[dict[str, Any]] = []
    roomy = _settings(settings).model_copy(update={"ask_budget_usd": 0.5})
    service = _service(
        roomy, fieldservice_config, _live(calls, [REFUSE, SITES_PER_CUSTOMER]), audit_engine
    )
    result = service.ask("fieldservice", "Sites per customer, with none as zero")
    assert result.refusal is None
    assert result.cost_usd == pytest.approx(0.008)
    assert [call["max_tokens"] for call in calls] == [100, 2048]
    assert calls[0]["schema_name"] == "Intent"
    assert calls[1]["schema_name"] == "SecondPassIntent"

    # A budget that fits the first call's worst case but not the second's after it: the
    # second pass is stopped before it is sent, and the first pass's reason stands.
    def worst(call: dict[str, Any]) -> float:
        size = len(canonical_json([m.model_dump() for m in call["messages"]]).encode())
        size += len(canonical_json(call["schema"]).encode())
        return worst_case_cost(PRICE, size, call["max_tokens"])

    first_worst = worst(calls[0]) + 0.0001
    assert first_worst < 0.004 + worst(calls[1])
    calls.clear()
    tight = _settings(settings).model_copy(update={"ask_budget_usd": first_worst})
    service = _service(
        tight, fieldservice_config, _live(calls, [REFUSE, SITES_PER_CUSTOMER]), audit_engine
    )
    result = service.ask("fieldservice", "Sites per customer, with none as zero")
    assert len(calls) == 1
    assert result.refusal == FIRST_REASON
    assert result.cost_usd == pytest.approx(0.004)
    assert result.validation["second_pass"]["stopped"] == "this question hit the spending limit"

    # In the eval, one guard spans the run and a budget stop ends it.
    calls.clear()
    gateway = _live(calls, [REFUSE, SITES_PER_CUSTOMER], guard=BudgetGuard(first_worst))
    eval_service = _service(_settings(settings), fieldservice_config, gateway, None)
    eval_service.reset_budget_per_ask = False
    with pytest.raises(BudgetExceededError):
        eval_service.ask("fieldservice", "Sites per customer, with none as zero")
    assert len(calls) == 1


def test_the_kill_switch_blocks_both_passes(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    calls: list[dict[str, Any]] = []
    gateway = _live(calls, [REFUSE, SITES_PER_CUSTOMER], live_answers_off=True)
    service = _service(_settings(settings), fieldservice_config, gateway, audit_engine)
    with pytest.raises(LiveAnswersOffError):
        service.ask("fieldservice", "Sites per customer, with none as zero")
    assert calls == []


class FillGateway(PassGateway):
    """Two first-pass fills from their own queues; the second pass from its queue."""

    def __init__(
        self,
        fill1: list[dict[str, Any] | str],
        fill2: list[dict[str, Any] | str],
        second: list[dict[str, Any] | str],
    ) -> None:
        super().__init__([], second)
        self.fills = {1: list(fill1), 2: list(fill2)}

    def _next(self, which: str, fill: int) -> dict[str, Any] | str:
        return self.fills[fill].pop(0) if which == "first" else self.queues[which].pop(0)


def test_with_agree_on_the_second_pass_runs_once_after_the_fills_refuse(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    both = _settings(settings, "agree,second_pass")
    gateway = FillGateway([REFUSE], [REFUSE], [SITES_PER_CUSTOMER])
    result = _service(both, fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "Sites per customer, with none as zero"
    )
    assert result.refusal is None
    assert result.intent == SITES_PER_CUSTOMER
    assert sorted(gateway.passes()) == ["first", "first", "second"]
    assert result.validation["first_pass"]["fills"][0]["ok"] is False
    assert result.cost_usd == pytest.approx(0.003)
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "answered"

    # One fill answers and the other refuses: still a refusal, so the second pass runs,
    # and when it refuses too the refusing fill's reason stands.
    gateway = FillGateway([COUNT_CUSTOMERS], [REFUSE], [REFUSE_AGAIN])
    result = _service(both, fieldservice_config, gateway, None).ask(
        "fieldservice", "Sites per customer, with none as zero"
    )
    assert result.refusal == FIRST_REASON
    assert "second_pass" in result.validation
    assert result.cost_usd == pytest.approx(0.003)

    # Both fills agree: no second pass.
    gateway = FillGateway([COUNT_CUSTOMERS], [COUNT_CUSTOMERS], [SITES_PER_CUSTOMER])
    result = _service(both, fieldservice_config, gateway, None).ask(
        "fieldservice", "How many customers?"
    )
    assert result.refusal is None
    assert gateway.passes() == ["first", "first"]


# One end-to-end ask per slot, through the fake model, checked against hand-written SQL.


def _ask_second(
    settings: Settings, config: dict[str, SchemaConfig], intent: dict[str, Any]
) -> list[tuple[Any, ...]]:
    gateway = PassGateway([REFUSE], [intent])
    result = _service(_settings(settings), config, gateway, None).ask("fieldservice", "q")
    assert result.refusal is None, result.validation
    return [tuple(r) for r in result.rows]


def test_end_to_end_keep_zero(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], sqlite_fieldservice: Engine
) -> None:
    intent = {
        "intent_type": "grouped_summary",
        "entity": "technicians",
        "group_by": [{"field": "full_name"}],
        "metrics": [
            {
                "agg": "count",
                "related": "work_orders",
                "where": [{"field": "status", "op": "eq", "value": "in_progress"}],
                "alias": "busy",
            }
        ],
    }
    rows = _ask_second(settings, fieldservice_config, intent)
    expected = _sql(
        sqlite_fieldservice,
        "SELECT t.id, t.full_name, (SELECT count(*) FROM work_orders w "
        "WHERE w.technician_id = t.id AND w.status = 'in_progress') "
        "FROM technicians t ORDER BY t.id",
    )
    assert rows == expected
    assert any(busy == 0 for *_, busy in rows)
    assert any(busy > 0 for *_, busy in rows)


def test_end_to_end_metric_calc(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], sqlite_fieldservice: Engine
) -> None:
    def where(status: str) -> list[dict[str, Any]]:
        return [{"field": "status", "op": "eq", "value": status}]

    intent = {
        "intent_type": "grouped_summary",
        "entity": "work_orders",
        "group_by": [{"field": "priority"}],
        "metrics": [
            {"agg": "count", "where": where("completed"), "alias": "done"},
            {"agg": "count", "where": where("cancelled"), "alias": "dropped"},
            {"agg": "calc", "op": "subtract", "left": "done", "right": "dropped", "alias": "net"},
        ],
        "order_by": [{"target": "net", "direction": "desc"}],
    }
    rows = _ask_second(settings, fieldservice_config, intent)
    expected = _sql(
        sqlite_fieldservice,
        "SELECT priority, sum(status = 'completed'), sum(status = 'cancelled'), "
        "CAST(sum(status = 'completed') - sum(status = 'cancelled') AS REAL) AS net "
        "FROM work_orders GROUP BY priority ORDER BY net DESC, priority",
    )
    assert rows == expected
    assert rows[0][1] > 0


def test_end_to_end_three_field_value(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], sqlite_fieldservice: Engine
) -> None:
    intent = {
        "intent_type": "summary",
        "entity": "work_order_parts",
        "metrics": [
            {
                "agg": "sum",
                "alias": "margin",
                "field": {
                    "op": "multiply",
                    "left": "quantity",
                    "right": {
                        "op": "subtract",
                        "left": "parts.unit_price",
                        "right": "parts.unit_cost",
                    },
                },
            }
        ],
    }
    ((margin,),) = _ask_second(settings, fieldservice_config, intent)
    ((expected,),) = _sql(
        sqlite_fieldservice,
        "SELECT sum(w.quantity * (p.unit_price - p.unit_cost)) "
        "FROM work_order_parts w JOIN parts p ON p.id = w.part_id",
    )
    assert margin == pytest.approx(expected)


# The second prompt


def test_the_second_prompt_keeps_every_first_prompt_rule_and_example(
    settings: Settings,
) -> None:
    features = _settings(settings).features
    first = system_prompt(features)
    second = second_system_prompt(features)
    rules = first[first.index("- unanswerable_reason:") : first.index("Examples, on a made-up")]
    out_of_reach = rules[rules.index("Still out of reach: ") :].split(". Also")[0]
    # With rank_within on, ranks within groups leave the out-of-reach list.
    without_ranks = out_of_reach.replace(
        "window functions (running totals, ranks within groups)", "running totals"
    )
    assert without_ranks != out_of_reach
    second_out = without_ranks.replace(", percentiles other than the median", "")
    assert second_out != without_ranks
    assert rules.replace(out_of_reach, "") in second.replace(second_out, "")
    assert second_out in second
    by_id = '"select": ["id", "team"]'
    for line in first.splitlines():
        if line.startswith(("Q: ", "A: ")):
            # The second prompt lists the made-up agents by name, not id.
            assert line.replace(by_id, '"select": ["name", "team"]') in second
    assert by_id not in second
    for slot in ('"related":', '"agg": "calc"', '"right": {"op": "subtract"'):
        assert slot in second
        assert slot not in first
    assert second.count('"intent_type": "unanswerable"') == 10


@pytest.mark.parametrize(
    ("off", "phrase"),
    [
        ("keep_zero", "totals of related rows that keep items with none"),
        ("metric_math", "arithmetic between two metrics"),
        ("computed3", "a value computed from more than two fields"),
    ],
)
def test_a_slot_switched_off_is_out_of_reach_in_the_second_prompt(
    settings: Settings, off: str, phrase: str
) -> None:
    features = _settings(settings).features - {off}
    second = second_system_prompt(features)
    assert phrase in second
    assert phrase not in second_system_prompt(_settings(settings).features)
    assert second_system_prompt(features) != second_system_prompt(features | {off})


def test_the_second_pass_schema_is_the_full_form_under_its_own_name() -> None:
    schema = SecondPassIntent.model_json_schema()
    assert schema["title"] == "SecondPassIntent"
    assert "related" in schema["$defs"]["Metric"]["properties"]
    assert "related" not in intent_v4.Intent.model_json_schema()["$defs"]["Metric"]["properties"]
