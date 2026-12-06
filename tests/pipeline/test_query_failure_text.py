"""A failed query in an agree or second-pass ask never puts the database driver's
message in the API response or the ask log: it can quote a stored value (s3)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import Engine

from askwell.bench.items import EvalItem
from askwell.bench.systems import AskwellSystem
from askwell.config import Settings
from askwell.core import executor as executor_module
from askwell.core.executor import ExecutionError
from askwell.pipeline.service import QUERY_FAILED, SchemaConfig
from tests.pipeline.test_second_agree import TwoFillGateway
from tests.pipeline.test_second_pass import (
    COUNT_CUSTOMERS,
    REFUSE,
    SITES_PER_CUSTOMER,
    PassGateway,
    _audit,
    _service,
)

LEAK = "value 'Jane Q. Customer' violates something"


@pytest.fixture(autouse=True)
def failing_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any, **__: Any) -> Any:
        raise ExecutionError(LEAK)

    monkeypatch.setattr(executor_module, "run", fail)


def _leaks(result: Any, audit_engine: Engine) -> bool:
    shown = json.dumps(result.to_dict())
    logged = json.dumps(_audit(audit_engine), default=str)
    return "Jane" in shown or "Jane" in logged


def test_one_fill_second_pass(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    on = settings.model_copy(update={"features_on": "second_pass", "features_off": "second_agree"})
    gateway = PassGateway([REFUSE], [SITES_PER_CUSTOMER])
    result = _service(on, fieldservice_config, gateway, audit_engine).ask("fieldservice", "q")
    assert result.refusal == QUERY_FAILED
    assert not _leaks(result, audit_engine)
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "error"


def test_two_fill_second_pass(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    on = settings.model_copy(update={"features_on": "second_pass"})
    gateway = TwoFillGateway([REFUSE], [SITES_PER_CUSTOMER], [SITES_PER_CUSTOMER])
    result = _service(on, fieldservice_config, gateway, audit_engine).ask("fieldservice", "q")
    assert result.refusal == QUERY_FAILED
    assert result.validation["error"] == QUERY_FAILED
    assert result.validation["first_pass"]["attempts"][0]["intent"] == REFUSE
    assert result.intent == SITES_PER_CUSTOMER
    assert not _leaks(result, audit_engine)
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "error"

    gateway = TwoFillGateway([REFUSE], [SITES_PER_CUSTOMER], [SITES_PER_CUSTOMER])
    service = _service(on, fieldservice_config, gateway, None)
    item = EvalItem("fs-x", "fieldservice", "in_schema", "q", "SELECT 1", False, "easy")
    answer = AskwellSystem(service, "fieldservice").answer(item, 1, None)
    assert answer.error == QUERY_FAILED
    assert not answer.refused
    assert answer.detail["second_pass"] == "failed"


@pytest.mark.parametrize(
    "fill2",
    [COUNT_CUSTOMERS, {**COUNT_CUSTOMERS, "metrics": [{"agg": "count", "alias": "n"}]}],
    ids=["same_plan", "different_plans"],
)
def test_agree(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    fill2: dict[str, Any],
) -> None:
    class Fills(TwoFillGateway):
        def _next(self, which: str, fill: int) -> Any:
            return COUNT_CUSTOMERS if fill == 1 else fill2

    on = settings.model_copy(update={"features_on": "agree"})
    gateway = Fills([], [], [])
    result = _service(on, fieldservice_config, gateway, audit_engine).ask("fieldservice", "q")
    assert result.refusal == QUERY_FAILED
    assert not _leaks(result, audit_engine)
