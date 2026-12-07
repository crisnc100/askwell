"""End to end through the fake model: a first-pass refusal, then two second-pass fills
that use a share of a group's total or the top rows within each group, agree, and are
answered with the rows a hand-written query gives."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine

from askwell.config import Settings
from askwell.pipeline.service import AskResult, SchemaConfig
from tests.pipeline.test_second_agree import TwoFillGateway
from tests.pipeline.test_second_pass import REFUSE, _service, _sql

SHARE = {
    "intent_type": "grouped_summary",
    "entity": "work_orders",
    "group_by": [{"field": "customers.region"}, {"field": "customers.name"}],
    "metrics": [
        {"agg": "count", "alias": "jobs"},
        {"agg": "share", "of": "jobs", "within": ["customers.region"], "alias": "region_part"},
    ],
}
LATEST = {
    "intent_type": "row_list",
    "entity": "work_orders",
    "select": ["technicians.full_name", "id"],
    "filters": [{"field": "completed_at", "op": "is_null", "value": False}],
    "rank_within": {
        "within": ["technicians.full_name"],
        "order_by": [{"target": "completed_at", "direction": "desc"}],
        "limit": 1,
    },
}


def _ask(settings: Settings, config: dict[str, SchemaConfig], intent: dict[str, Any]) -> AskResult:
    gateway = TwoFillGateway([REFUSE], [intent], [intent])
    on = settings.model_copy(update={"features_on": "second_pass"})
    assert {"second_agree", "share", "rank_within"} <= on.features
    result = _service(on, config, gateway, None).ask("fieldservice", "q")
    assert result.refusal is None, result.validation
    assert result.validation["first_pass"]["ok"] is False
    return result


def test_end_to_end_share_of_a_group_total(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], sqlite_fieldservice: Engine
) -> None:
    result = _ask(settings, fieldservice_config, SHARE)
    counts = _sql(
        sqlite_fieldservice,
        "SELECT c.region, c.id, c.name, count(*) FROM work_orders w "
        "JOIN sites s ON s.id = w.site_id JOIN customers c ON c.id = s.customer_id "
        "GROUP BY c.region, c.id, c.name ORDER BY c.region, c.id, c.name",
    )
    totals: dict[Any, int] = {}
    for region, _, _, n in counts:
        totals[region] = totals.get(region, 0) + n
    expected = [(*row, row[3] / totals[row[0]]) for row in counts]
    rows = [tuple(r) for r in result.rows]
    assert [r[:4] for r in rows] == [r[:4] for r in expected]
    assert all(abs(a[4] - b[4]) < 1e-9 for a, b in zip(rows, expected, strict=True))
    assert result.columns[-1] == "region_part"


def test_end_to_end_top_row_within_each_group(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], sqlite_fieldservice: Engine
) -> None:
    result = _ask(settings, fieldservice_config, LATEST)
    ordered = _sql(
        sqlite_fieldservice,
        "SELECT t.id, t.full_name, w.id FROM work_orders w "
        "JOIN technicians t ON t.id = w.technician_id WHERE w.completed_at IS NOT NULL "
        "ORDER BY t.id, w.completed_at DESC, w.id",
    )
    latest: dict[int, tuple[Any, ...]] = {}
    for tech, name, job in ordered:
        latest.setdefault(tech, (name, job))
    assert [tuple(r) for r in result.rows] == [latest[t] for t in sorted(latest)]
    assert result.columns == ["technicians__full_name", "id"]
    assert result.tied_at_cutoff is False


def test_an_answer_reports_a_tie_within_a_group_on_its_own(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig]
) -> None:
    result = _ask(settings, fieldservice_config, LATEST)
    shown = result.to_dict()
    assert shown["tied_within_group"] is result.tied_within_group
    assert shown["tied_at_cutoff"] is False
