"""Two fills agree only when their results have the same number of columns, empty
results included (x1). Column names may differ: an alias is not a different value."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from askwell.config import Settings
from askwell.pipeline.service import SchemaConfig, rows_agree
from tests.pipeline.test_second_agree import TwoFillGateway
from tests.pipeline.test_second_pass import FIRST_REASON, REFUSE, _service

NOBODY = [{"field": "id", "op": "eq", "value": -1}]
IDS = {"intent_type": "row_list", "entity": "customers", "select": ["id"], "filters": NOBODY}
IDS_AND_NAMES = {**IDS, "select": ["id", "name"]}


def test_empty_results_of_different_widths_do_not_agree() -> None:
    assert not rows_agree([], [], ordered=False, row_cap=10, columns=(["id"], ["id", "name"]))
    assert rows_agree([], [], ordered=False, row_cap=10, columns=(["id"], ["customer"]))
    assert not rows_agree(
        [(1,)], [(1, "a")], ordered=False, row_cap=10, columns=(["id"], ["id", "name"])
    )


def test_second_pass_fills_with_different_columns_and_no_rows_do_not_answer(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], audit_engine: Engine
) -> None:
    on = settings.model_copy(update={"features_on": "second_pass"})
    gateway = TwoFillGateway([REFUSE], [IDS], [IDS_AND_NAMES])
    result = _service(on, fieldservice_config, gateway, audit_engine).ask("fieldservice", "q")
    assert result.refusal == FIRST_REASON
    assert result.validation["second_pass"]["disagreed"] is True

    gateway = TwoFillGateway([REFUSE], [IDS], [IDS])
    result = _service(on, fieldservice_config, gateway, None).ask("fieldservice", "q")
    assert result.refusal is None
    assert result.rows == []


@pytest.mark.parametrize(("fill2", "asks"), [(IDS_AND_NAMES, True), (IDS, False)])
def test_agree_fills_with_different_columns_and_no_rows_ask_which(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    audit_engine: Engine,
    fill2: dict[str, Any],
    asks: bool,
) -> None:
    class Fills(TwoFillGateway):
        def _next(self, which: str, fill: int) -> Any:
            return IDS if fill == 1 else fill2

    on = settings.model_copy(update={"features_on": "agree"})
    result = _service(on, fieldservice_config, Fills([], [], []), audit_engine).ask(
        "fieldservice", "q"
    )
    assert (result.clarification is not None) is asks
    assert result.refusal is None
