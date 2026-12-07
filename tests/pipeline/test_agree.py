"""Two-fill agreement (`agree` feature switch): every Goal 1 rule, parallel execution,
both-directions row comparison, budget/kill-switch accounting, and clarification audit."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, select

from askwell.config import Settings
from askwell.core.audit import AuditLog, ask_log, params_hash
from askwell.core.features import DEFAULT, DEFAULT_OFF
from askwell.core.intent import Intent
from askwell.llm.budget import BudgetGuard
from askwell.llm.daily import DailySpend
from askwell.llm.errors import BudgetExceededError, LiveAnswersOffError, ParseError
from askwell.llm.gateway import Gateway
from askwell.llm.pricing import ModelPrice
from askwell.llm.types import ChatMessage, LLMResult, RawResponse
from askwell.pipeline.describe import describe_intent
from askwell.pipeline.service import CLARIFICATION_PROMPT, AskService, SchemaConfig, rows_agree
from askwell.workspace.ask import explain

UNPAID = {
    "intent_type": "summary",
    "entity": "invoices",
    "metrics": [{"agg": "count"}],
    "filters": [{"field": "status", "op": "eq", "value": "unpaid"}],
}

UNPAID_CONDITIONAL = {
    "intent_type": "summary",
    "entity": "invoices",
    "metrics": [
        {
            "agg": "count",
            "alias": "unpaid_count",
            "where": [{"field": "status", "op": "eq", "value": "unpaid"}],
        }
    ],
}

PAID = {
    "intent_type": "summary",
    "entity": "invoices",
    "metrics": [{"agg": "count", "alias": "paid_count"}],
    "filters": [{"field": "status", "op": "eq", "value": "paid"}],
}


class PerFillGateway:
    """Test double that routes each fill (1 or 2) to its own scripted answer queue."""

    mode = "replay"
    guard = None

    def __init__(
        self,
        fill1: list[dict[str, Any] | str],
        fill2: list[dict[str, Any] | str],
        *,
        cost_per_call: float = 0.001,
        barrier: threading.Barrier | None = None,
    ) -> None:
        self.queues: dict[int, list[dict[str, Any] | str]] = {1: list(fill1), 2: list(fill2)}
        self.calls: list[tuple[int, list[ChatMessage]]] = []
        self.cost_per_call = cost_per_call
        self.barrier = barrier
        self._lock = threading.Lock()

    def complete(
        self, *, messages: list[ChatMessage], fill: int = 1, **_: Any
    ) -> LLMResult[Intent]:
        if self.barrier is not None:
            self.barrier.wait(timeout=5.0)
        with self._lock:
            self.calls.append((fill, messages))
            answer = self.queues[fill].pop(0)
        content = answer if isinstance(answer, str) else json.dumps(answer)
        raw = RawResponse(content=content, parsed=None, usage={}, model="test/double")
        try:
            value = Intent.model_validate_json(content)
        except ValueError as exc:
            err = ParseError("not an intent", content)
            err.cost_usd = self.cost_per_call
            raise err from exc
        return LLMResult[Intent](
            value=value,
            raw=raw,
            cost_usd=self.cost_per_call,
            cost_source="replay",
            replayed=True,
            key=f"k-{fill}",
        )


def _agree_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"features_on": "agree"})


def _audit(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(ask_log)).mappings()]


def _service(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    gateway: Any,
    audit_engine: Engine,
) -> AskService:
    return AskService(
        _agree_settings(settings),
        fieldservice_config,
        gateway,
        AuditLog(audit_engine),
        model="test/double",
    )


def test_agree_feature_is_off_by_default_and_turns_on() -> None:
    assert "agree" in DEFAULT_OFF
    assert "agree" not in DEFAULT
    assert "agree" not in Settings(_env_file=None).features  # pyright: ignore[reportCallIssue]
    enabled = Settings(_env_file=None, features_on="agree")  # pyright: ignore[reportCallIssue]
    assert enabled.features == DEFAULT | {"agree"}


def test_both_fills_run_in_parallel_and_same_plan_answers_once(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    # A 2-party barrier proves both fills execute concurrently rather than sequentially.
    barrier = threading.Barrier(2)
    gw = PerFillGateway([UNPAID], [UNPAID], cost_per_call=0.002, barrier=barrier)
    service = _service(settings, fieldservice_config, gw, audit_engine)

    result = service.ask("fieldservice", "How many invoices are unpaid?")
    assert result.refusal is None
    assert result.clarification is None
    assert result.rows == [[161]]
    assert result.cost_usd == pytest.approx(0.004)
    assert sorted(fill for fill, _ in gw.calls) == [1, 2]
    rows = _audit(audit_engine)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "answered"
    assert rows[0]["cost_usd"] == pytest.approx(0.004)


def test_different_plans_with_identical_rows_agree_and_answer_once(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    gw = PerFillGateway([UNPAID], [UNPAID_CONDITIONAL], cost_per_call=0.0015)
    service = _service(settings, fieldservice_config, gw, audit_engine)

    result = service.ask("fieldservice", "How many invoices are unpaid?")
    assert result.refusal is None
    assert result.clarification is None
    assert result.rows == [[161]]
    assert result.cost_usd == pytest.approx(0.003)
    rows = _audit(audit_engine)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "answered"
    assert rows[0]["row_count"] == 1


@pytest.mark.parametrize(
    "second_order",
    [[], [{"target": "id", "direction": "asc"}]],
    ids=["one_ordered", "both_ordered"],
)
def test_agreement_compares_row_order_when_both_fills_sort(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    second_order: list[dict[str, str]],
) -> None:
    fill = {
        "intent_type": "row_list",
        "entity": "customers",
        "select": ["id"],
        "filters": [{"field": "id", "op": "in", "values": [1, 2]}],
    }
    descending = {**fill, "order_by": [{"target": "id", "direction": "desc"}]}
    gateway = PerFillGateway([descending], [{**fill, "order_by": second_order}])
    result = _service(settings, fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "List customer IDs 1 and 2."
    )
    assert result.refusal is None
    if second_order:
        assert result.clarification is not None
        assert [option.rows for option in result.clarification.options] == [[[2], [1]], [[1], [2]]]
    else:
        assert result.clarification is None
        assert result.rows == [[2], [1]]


def test_different_rows_return_clarification_with_plain_descriptions_and_record_pick(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    gw = PerFillGateway([UNPAID], [PAID], cost_per_call=0.001)
    service = _service(settings, fieldservice_config, gw, audit_engine)

    result = service.ask("fieldservice", "How many invoices need attention?")
    assert result.refusal is None
    assert result.sql is None
    assert result.rows == []
    assert result.intent is None
    assert result.cost_usd == pytest.approx(0.002)
    assert result.clarification is not None
    assert result.clarification.prompt == CLARIFICATION_PROMPT
    assert len(result.clarification.options) == 2

    opt0, opt1 = result.clarification.options
    assert "unpaid" in opt0.description.lower()
    assert "paid" in opt1.description.lower()
    assert opt0.description != opt1.description
    assert opt0.rows == [[161]]
    assert opt1.rows != opt0.rows
    assert opt0.sql
    assert opt1.sql

    # Clarification is not treated as a refusal by workspace explain().
    assert explain(result.to_dict()) is None

    # One clarified row in ask_log before picking (no SQL or result rows stored).
    audit_rows = _audit(audit_engine)
    assert len(audit_rows) == 1
    assert audit_rows[0]["outcome"] == "clarified"
    assert audit_rows[0]["sql"] is None
    assert audit_rows[0]["row_count"] is None

    # Picking option 1 records the pick in ask_log without another model call.
    calls_before = len(gw.calls)
    assert service.record_pick(result.trace_id, 1) is True
    assert len(gw.calls) == calls_before
    updated = _audit(audit_engine)[0]
    assert updated["outcome"] == "clarified"
    assert updated["sql"] == opt1.sql
    assert updated["params_hash"] == params_hash(opt1.params)
    assert updated["row_count"] == len(opt1.rows)
    validation = json.loads(updated["validation"])
    assert validation["picked"] == 1
    # Unknown trace or out-of-range choice returns False.
    assert service.record_pick("missing-trace", 0) is False
    assert service.record_pick(result.trace_id, 5) is False


def test_rows_agree_checks_both_directions_so_extra_columns_do_not_agree(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    # results_match alone allows extra columns on `got`, so agreement must check both ways.
    wide = [(1, "Acme"), (2, "Beta")]
    narrow = [("Acme",), ("Beta",)]
    assert not rows_agree(wide, narrow, ordered=False, row_cap=100)
    assert not rows_agree(narrow, wide, ordered=False, row_cap=100)
    # Same width with reordered columns disagrees (no column-permutation search).
    swapped = [("Acme", 1), ("Beta", 2)]
    assert not rows_agree(wide, swapped, ordered=False, row_cap=100)
    # Ordered results in opposite order do not agree.
    assert not rows_agree([(1,), (2,)], [(2,), (1,)], ordered=True, row_cap=100)

    # End-to-end: one fill selects [id, name], the other selects [name] -> must clarify.
    fill1 = {"intent_type": "row_list", "entity": "customers", "select": ["id", "name"], "limit": 3}
    fill2 = {"intent_type": "row_list", "entity": "customers", "select": ["name"], "limit": 3}
    gw = PerFillGateway([fill1], [fill2])
    service = _service(settings, fieldservice_config, gw, audit_engine)
    result = service.ask("fieldservice", "List three customers.")
    assert result.clarification is not None
    assert len(result.clarification.options) == 2
    assert result.clarification.options[0].columns == ["id", "name"]
    assert result.clarification.options[1].columns == ["name"]


def test_one_fill_refuses_and_other_validates_refuses_with_refusing_reason(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    refusal_intent = {
        "intent_type": "unanswerable",
        "unanswerable_reason": "need customer satisfaction scores",
    }
    gw = PerFillGateway([UNPAID], [refusal_intent], cost_per_call=0.001)
    service = _service(settings, fieldservice_config, gw, audit_engine)

    result = service.ask("fieldservice", "How many unhappy unpaid invoices?")
    assert result.refusal == "need customer satisfaction scores"
    assert result.clarification is None
    assert result.sql is None
    assert result.rows == []
    assert result.cost_usd == pytest.approx(0.002)
    explanation = explain(result.to_dict())
    assert explanation is not None
    assert "need customer satisfaction scores" in explanation["message"]
    assert _audit(audit_engine)[0]["outcome"] == "refused"


def test_one_fill_fails_validation_after_retry_and_other_validates_refuses(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    bad = {"intent_type": "row_list", "entity": "users", "select": ["email"]}
    # Fill 1 fails validation twice; fill 2 validates. Refusal must win and explain hidden_field.
    gw = PerFillGateway([bad, bad], [UNPAID], cost_per_call=0.001)
    service = _service(settings, fieldservice_config, gw, audit_engine)

    result = service.ask("fieldservice", "List user emails for unpaid invoices.")
    assert result.refusal == "no valid query after 2 attempts (hidden_field)"
    assert result.clarification is None
    assert result.sql is None
    assert result.cost_usd == pytest.approx(0.003)
    explanation = explain(result.to_dict())
    assert explanation is not None
    assert "hid" in explanation["message"].lower()


def test_both_fills_refuse_refuses_as_today(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    r1 = {"intent_type": "unanswerable", "unanswerable_reason": "no marketing spend table"}
    r2 = {"intent_type": "unanswerable", "unanswerable_reason": "marketing data is absent"}
    gw = PerFillGateway([r1], [r2], cost_per_call=0.001)
    service = _service(settings, fieldservice_config, gw, audit_engine)

    result = service.ask("fieldservice", "What was marketing spend?")
    assert result.refusal == "no marketing spend table"
    assert result.clarification is None
    assert result.sql is None
    assert result.cost_usd == pytest.approx(0.002)
    assert _audit(audit_engine)[0]["outcome"] == "refused"


def test_model_never_receives_result_rows_even_when_clarifying(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    fill1 = {
        "intent_type": "row_list",
        "entity": "customers",
        "select": ["name"],
        "order_by": [{"target": "name", "direction": "asc"}],
        "limit": 3,
    }
    fill2 = {
        "intent_type": "row_list",
        "entity": "customers",
        "select": ["name"],
        "order_by": [{"target": "name", "direction": "desc"}],
        "limit": 3,
    }
    gw = PerFillGateway([fill1], [fill2])
    service = _service(settings, fieldservice_config, gw, audit_engine)

    result = service.ask("fieldservice", "Name three customers.")
    assert result.clarification is not None
    sent = " ".join(m.content for _, msgs in gw.calls for m in msgs)
    for opt in result.clarification.options:
        assert opt.rows
        for (name,) in opt.rows:
            assert str(name) not in sent


def test_budget_and_daily_cap_count_both_fills_and_kill_switch_blocks(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    tmp_path: Path,
) -> None:
    price = ModelPrice(prompt_per_token=1e-6, completion_per_token=2e-6)
    calls: list[int] = []
    lock = threading.Lock()

    def transport(**_: Any) -> RawResponse:
        with lock:
            calls.append(1)
        return RawResponse(
            content=json.dumps(UNPAID),
            parsed=UNPAID,
            usage={"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.004},
            model="test/model",
        )

    # Budget fits both fills: daily spend settles to the sum of both fills (0.008).
    daily = DailySpend(tmp_path / "spend.sqlite", cap_usd=1.0)
    gw = Gateway(
        mode="live",
        store=None,
        transport=transport,
        price_lookup=lambda _m: price,
        guard=BudgetGuard(1.0),
        max_tokens=100,
        daily=daily,
    )
    agree_settings = _agree_settings(settings).model_copy(update={"ask_budget_usd": 0.10})
    service = AskService(
        agree_settings, fieldservice_config, gw, AuditLog(audit_engine), model="test/model"
    )
    res = service.ask("fieldservice", "How many invoices are unpaid?")
    assert res.refusal is None
    assert len(calls) == 2
    assert res.cost_usd == pytest.approx(0.008)
    assert daily.spent_today() == pytest.approx(0.008)

    # Budget fits one fill's worst case, not two: second fill is refused by the guard.
    calls.clear()
    # Worst case for this prompt (~15k bytes * 1e-6 + 100 * 2e-6) is ~0.015-0.025 USD.
    # Measure exact single-call worst case by giving a tight budget that fits 1 call only.
    tight = agree_settings.model_copy(update={"ask_budget_usd": 0.025})
    tight_service = AskService(
        tight, fieldservice_config, gw, AuditLog(audit_engine), model="test/model"
    )
    tight_res = tight_service.ask("fieldservice", "How many invoices are unpaid?")
    assert tight_res.refusal == "this question hit the spending limit"
    assert len(calls) == 1
    assert tight_res.cost_usd == pytest.approx(0.004)

    # In eval mode (reset_budget_per_ask=False), budget stop raises BudgetExceededError.
    calls.clear()
    eval_gw = Gateway(
        mode="live",
        store=None,
        transport=transport,
        price_lookup=lambda _m: price,
        guard=BudgetGuard(0.025),
        max_tokens=100,
    )
    eval_service = AskService(
        agree_settings, fieldservice_config, eval_gw, None, model="test/model"
    )
    eval_service.reset_budget_per_ask = False
    with pytest.raises(BudgetExceededError):
        eval_service.ask("fieldservice", "How many invoices are unpaid?")
    assert len(calls) == 1
    assert eval_gw.guard is not None
    assert eval_gw.guard.spent_usd == pytest.approx(0.004)

    # Kill switch blocks all live fills before calling transport.
    calls.clear()
    off_gw = Gateway(
        mode="live",
        store=None,
        transport=transport,
        price_lookup=lambda _m: price,
        guard=BudgetGuard(1.0),
        max_tokens=100,
        live_answers_off=True,
    )
    off_service = AskService(
        agree_settings, fieldservice_config, off_gw, AuditLog(audit_engine), model="test/model"
    )
    with pytest.raises(LiveAnswersOffError):
        off_service.ask("fieldservice", "How many invoices are unpaid?")
    assert calls == []


def test_describe_intent_renders_each_intent_shape_plainly() -> None:
    summary = Intent.model_validate(UNPAID)
    assert "invoices" in describe_intent(summary)
    assert "status = unpaid" in describe_intent(summary)

    grouped = Intent.model_validate(
        {
            "intent_type": "grouped_summary",
            "entity": "orders",
            "metrics": [{"agg": "count", "alias": "orders"}],
            "group_by": [{"field": "customers.name"}],
            "order_by": [{"target": "orders", "direction": "desc"}],
            "limit": 2,
        }
    )
    g_text = describe_intent(grouped)
    assert "grouped by customers.name" in g_text
    assert "limit 2" in g_text

    series = Intent.model_validate(
        {
            "intent_type": "date_series",
            "entity": "orders",
            "grain": "month",
            "series": [
                {"metric": {"agg": "count"}, "date_field": "order_date", "alias": "placed"},
                {
                    "metric": {"agg": "count"},
                    "date_field": "customers.signup_date",
                    "alias": "by_signup",
                },
            ],
        }
    )
    s_text = describe_intent(series)
    assert "Per month on orders" in s_text
    assert "order_date" in s_text
    assert "customers.signup_date" in s_text

    per_intent = Intent.model_validate(
        {
            "intent_type": "summary",
            "entity": "tickets",
            "per": {
                "group_by": [{"field": "agent_id"}],
                "metrics": [{"agg": "sum", "field": "minutes", "alias": "agent_minutes"}],
                "having": [{"metric": "agent_minutes", "op": "gt", "value": 10}],
            },
            "metrics": [{"agg": "median", "field": "agent_minutes", "alias": "median_minutes"}],
        }
    )
    p_text = describe_intent(per_intent)
    assert "median" in p_text
    assert "per agent_id" in p_text


def test_rows_agree_normalizes_values_and_checks_multiset_without_column_permutations() -> None:
    assert rows_agree([], [], ordered=False, row_cap=100)
    assert not rows_agree([(1,)], [], ordered=False, row_cap=100)
    assert not rows_agree([], [(1,)], ordered=False, row_cap=100)

    # Values normalized as compare.py does agree across equivalent representations.
    a = [
        (Decimal("10.0"), date(2025, 1, 1), None, float("nan"), -0.0, True),
        (2, "2025-01-02T00:00:00", "ok", 3.5, 0, False),
    ]
    b = [
        (2.0, date(2025, 1, 2), "ok", Decimal("3.5"), 0.0, 0),
        (10, datetime(2025, 1, 1, tzinfo=UTC), None, float("nan"), 0.0, 1),
    ]
    assert rows_agree(a, b, ordered=False, row_cap=100)
    assert not rows_agree(a, b, ordered=True, row_cap=100)
    assert rows_agree(a, list(reversed(b)), ordered=True, row_cap=100)

    # NULL never equals 0, multisets respect multiplicity, and exact normalized equality applies.
    assert not rows_agree([(None,)], [(0,)], ordered=False, row_cap=100)
    assert not rows_agree([(1,), (1,), (2,)], [(1,), (2,), (2,)], ordered=False, row_cap=100)
    assert not rows_agree([(1.0,)], [(1.0 + 1e-7,)], ordered=False, row_cap=100)

    # Row cap applies to both inputs.
    assert rows_agree([(1,), (2,), (3,)], [(1,), (2,), (99,)], ordered=True, row_cap=2)


def test_rows_agree_handles_wide_1000_row_adversarial_input_without_column_search() -> None:
    # 1,000 rows x 8 columns of close floats: worst case for permutation or pairwise matching.
    rows_a = [tuple(1.0 + ((i + c) % 7) * 1e-7 for c in range(8)) for i in range(1000)]
    rows_reversed = list(reversed(rows_a))
    rows_shifted_cols = [(*row[1:], row[0]) for row in rows_a]

    started = time.monotonic()
    assert rows_agree(rows_a, rows_reversed, ordered=False, row_cap=1000)
    assert not rows_agree(rows_a, rows_shifted_cols, ordered=False, row_cap=1000)
    assert time.monotonic() - started < 1.0
