from __future__ import annotations

from collections import defaultdict
from statistics import quantiles
from typing import Any

import pytest
from sqlalchemy import Engine

from askwell.config import Settings
from askwell.core.intent import Intent
from askwell.pipeline.describe import describe_intent
from askwell.pipeline.service import AskResult, SchemaConfig
from tests.pipeline.test_second_agree import TwoFillGateway
from tests.pipeline.test_second_pass import REFUSE, _service, _sql

REGION = [{"field": "customers.region"}]
PERCENTILE = {
    "intent_type": "grouped_summary",
    "entity": "invoices",
    "group_by": REGION,
    "metrics": [{"agg": "percentile", "field": "amount", "percentile": 75, "alias": "p75"}],
}
MEDIAN = {**PERCENTILE, "metrics": [{"agg": "median", "field": "amount"}]}
GROUPED_PER = {
    "intent_type": "grouped_summary",
    "entity": "work_orders",
    "group_by": REGION,
    "per": {
        "group_by": [{"field": "site_id"}],
        "metrics": [{"agg": "count", "alias": "jobs"}],
    },
    "metrics": [{"agg": "avg", "field": "jobs", "alias": "avg_jobs"}],
}


def _ask(
    settings: Settings,
    config: dict[str, SchemaConfig],
    intent: dict[str, Any],
    first: dict[str, Any],
) -> AskResult:
    gateway = TwoFillGateway([first, REFUSE], [intent], [intent])
    on = settings.model_copy(update={"features_on": "second_pass"})
    result = _service(on, config, gateway, None).ask("fieldservice", "q")
    assert result.refusal is None, result.validation
    assert result.intent == intent
    assert result.validation["first_pass"]["ok"] is False
    assert [fill["ok"] for fill in result.validation["fills"]] == [True, True]
    assert gateway.passes().count("first") == 2
    assert gateway.second_fills() == [1, 2]
    return result


def test_percentile_is_answered_after_two_agreeing_fills(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], sqlite_fieldservice: Engine
) -> None:
    result = _ask(settings, fieldservice_config, PERCENTILE, MEDIAN)
    samples: dict[str, list[float]] = defaultdict(list)
    for region, amount in _sql(
        sqlite_fieldservice,
        "SELECT c.region, i.amount FROM invoices i JOIN work_orders w ON w.id = i.work_order_id "
        "JOIN sites s ON s.id = w.site_id JOIN customers c ON c.id = s.customer_id "
        "WHERE trim(c.region) <> '' AND i.amount IS NOT NULL ORDER BY c.region",
    ):
        samples[region].append(amount)
    assert result.columns == ["customers__region", "p75"]
    assert [region for region, _ in result.rows] == sorted(samples)
    expected = [
        quantiles(values, method="inclusive")[2] if len(values) > 1 else values[0]
        for _, values in sorted(samples.items())
    ]
    assert [value for _, value in result.rows] == pytest.approx(expected)


def test_outer_grouping_is_answered_after_two_agreeing_fills(
    settings: Settings, fieldservice_config: dict[str, SchemaConfig], sqlite_fieldservice: Engine
) -> None:
    result = _ask(settings, fieldservice_config, GROUPED_PER, GROUPED_PER)
    expected = _sql(
        sqlite_fieldservice,
        "WITH counts AS (SELECT site_id, COUNT(*) AS jobs FROM work_orders "
        "WHERE site_id IS NOT NULL GROUP BY site_id) "
        "SELECT c.region, AVG(counts.jobs) FROM counts "
        "JOIN sites s ON s.id = counts.site_id JOIN customers c ON c.id = s.customer_id "
        "WHERE trim(c.region) <> '' GROUP BY c.region ORDER BY c.region",
    )
    assert result.columns == ["customers__region", "avg_jobs"]
    assert [tuple(row) for row in result.rows] == expected


@pytest.mark.parametrize("intent", [MEDIAN, GROUPED_PER])
@pytest.mark.parametrize("features_on", ["", "agree"])
def test_first_pass_cannot_use_the_new_shapes_when_second_pass_is_off(
    settings: Settings,
    fieldservice_config: dict[str, SchemaConfig],
    intent: dict[str, Any],
    features_on: str,
) -> None:
    gateway = TwoFillGateway([intent, intent] * 2, [], [])
    configured = settings.model_copy(update={"features_on": features_on})
    result = _service(configured, fieldservice_config, gateway, None).ask("fieldservice", "q")
    assert result.validation["ok"] is False
    assert result.sql is None
    assert set(gateway.passes()) == {"first"}


def test_description_identifies_the_percentile_and_the_two_grouping_levels() -> None:
    grouped = {
        **GROUPED_PER,
        "metrics": [
            {"agg": "percentile", "field": "jobs", "percentile": 87.5},
        ],
    }
    assert describe_intent(Intent.model_validate(PERCENTILE)) == (
        "P75 (percentile 75 of amount) on invoices, grouped by customers.region"
    )
    assert describe_intent(Intent.model_validate(grouped)) == (
        "Percentile 87.5 of jobs, from work_orders (per site_id: jobs (count of work_orders)), "
        "grouped by customers.region"
    )
