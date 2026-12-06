"""Every path that catches a failed query keeps the driver's message for the operator:
one warning in the server log with the ask's trace id, and never in the answer or the
ask log (f2)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine

from askwell.config import Settings
from askwell.core import executor as executor_module
from askwell.core.executor import ExecutionError
from askwell.pipeline.service import QUERY_FAILED, SchemaConfig
from tests.pipeline.test_second_agree import TwoFillGateway
from tests.pipeline.test_second_pass import (
    COUNT_CUSTOMERS,
    REFUSE,
    SITES_PER_CUSTOMER,
    _audit,
    _service,
)

LEAK = "duplicate value 'Jane Q. Customer' on db.internal:5432"
OTHER_COUNT = {**COUNT_CUSTOMERS, "metrics": [{"agg": "count", "alias": "n"}]}


@pytest.fixture(autouse=True)
def failing_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any, **__: Any) -> Any:
        raise ExecutionError(LEAK)

    monkeypatch.setattr(executor_module, "run", fail)


class Scripted(TwoFillGateway):
    """First-pass fills and second-pass fills each from their own fixed answer."""

    def __init__(self, first: dict[str, Any], first2: dict[str, Any], second: list[Any]) -> None:
        super().__init__([], second[:1] * 2, second[1:] * 2)
        self.first_fills = {1: first, 2: first2}

    def _next(self, which: str, fill: int) -> Any:
        if which == "first":
            return self.first_fills[fill]
        return super()._next(which, fill)


PATHS: dict[str, tuple[str, str, Callable[[], Scripted]]] = {
    "plain": ("", "", lambda: Scripted(COUNT_CUSTOMERS, COUNT_CUSTOMERS, [])),
    "agree_same_plan": ("agree", "", lambda: Scripted(COUNT_CUSTOMERS, COUNT_CUSTOMERS, [])),
    "agree_different_plans": ("agree", "", lambda: Scripted(COUNT_CUSTOMERS, OTHER_COUNT, [])),
    "second_one_fill": (
        "second_pass",
        "second_agree",
        lambda: Scripted(REFUSE, REFUSE, [SITES_PER_CUSTOMER, SITES_PER_CUSTOMER]),
    ),
    "second_two_fills": (
        "second_pass",
        "",
        lambda: Scripted(REFUSE, REFUSE, [SITES_PER_CUSTOMER, SITES_PER_CUSTOMER]),
    ),
}


@pytest.mark.parametrize("path", sorted(PATHS))
def test_the_driver_message_goes_to_the_server_log_only(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    path: str,
) -> None:
    on, off, make = PATHS[path]
    gateway = make()
    configured = settings.model_copy(update={"features_on": on, "features_off": off})
    with caplog.at_level(logging.WARNING, logger="askwell.ask"):
        result = _service(configured, fieldservice_config, gateway, audit_engine).ask(
            "fieldservice", "q"
        )
    assert result.refusal == QUERY_FAILED
    logged = [r for r in caplog.records if r.name == "askwell.ask" and LEAK in r.getMessage()]
    assert len(logged) == 1
    assert logged[0].levelno == logging.WARNING
    assert result.trace_id in logged[0].getMessage()
    assert "Jane" not in json.dumps(result.to_dict())
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "error"
    assert "Jane" not in json.dumps(row, default=str)
