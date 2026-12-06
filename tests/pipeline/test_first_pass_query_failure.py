"""A failed first-pass query says only "the query failed": the driver's message, which
can quote a stored value or name the database's host and port, stays out of the answer
(x3). The ask log row is the executor's, as before, and readers of the text still work."""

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
from askwell.workspace.ask import explain
from tests.pipeline.test_second_pass import COUNT_CUSTOMERS, PassGateway, _audit, _service

LEAK = 'connection to server at "db.internal" (10.0.0.7), port 5432 failed'


@pytest.fixture(autouse=True)
def failing_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any, **__: Any) -> Any:
        raise ExecutionError(LEAK)

    monkeypatch.setattr(executor_module, "run", fail)


def test_the_answer_says_only_that_the_query_failed(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    gateway = PassGateway([COUNT_CUSTOMERS])
    result = _service(settings, fieldservice_config, gateway, audit_engine).ask(
        "fieldservice", "How many customers?"
    )
    assert result.refusal == QUERY_FAILED
    assert "10.0.0.7" not in json.dumps(result.to_dict())
    (row,) = _audit(audit_engine)
    assert row["outcome"] == "error"
    assert row["sql"] is not None
    assert "10.0.0.7" not in json.dumps(row, default=str)

    shown = explain(result.to_dict())
    assert shown is not None
    assert shown["message"] == "The database could not run the query."


def test_the_eval_still_records_a_failed_query_as_an_error(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig]
) -> None:
    service = _service(settings, fieldservice_config, PassGateway([COUNT_CUSTOMERS]), None)
    item = EvalItem("fs-x", "fieldservice", "in_schema", "q", "SELECT 1", False, "easy")
    answer = AskwellSystem(service, "fieldservice").answer(item, 1, None)
    assert answer.error == QUERY_FAILED
    assert not answer.refused
