"""The plain-words description of an intent covers the full form's slots."""

from __future__ import annotations

from askwell.core.intent import Intent
from askwell.pipeline.describe import describe_intent


def test_a_keep_zero_total_says_it_counts_zero_for_none() -> None:
    intent = Intent.model_validate(
        {
            "intent_type": "grouped_summary",
            "entity": "technicians",
            "group_by": [{"field": "full_name"}],
            "metrics": [
                {
                    "agg": "count",
                    "related": "work_orders",
                    "where": [{"field": "status", "op": "eq", "value": "open"}],
                    "alias": "open_jobs",
                },
                {"agg": "sum", "related": "work_orders", "field": "labor_hours"},
            ],
        }
    )
    assert describe_intent(intent) == (
        "Open_jobs (count of work_orders per technicians row, 0 when none, only work_orders "
        "where status = open), sum of labor_hours over work_orders per technicians row, "
        "0 when none on technicians, grouped by full_name"
    )


def test_a_calc_names_both_metrics_and_the_operation() -> None:
    intent = Intent.model_validate(
        {
            "intent_type": "summary",
            "entity": "invoices",
            "metrics": [
                {"agg": "sum", "field": "amount", "alias": "billed"},
                {"agg": "count", "alias": "n"},
                {"agg": "calc", "op": "divide", "left": "billed", "right": "n", "alias": "each"},
                {"agg": "calc", "op": "subtract", "left": "billed", "right": "n"},
            ],
        }
    )
    assert describe_intent(intent) == (
        "Billed (sum of amount), n (count of invoices), each: billed divided by n, "
        "billed minus n on invoices"
    )


def test_a_three_field_value_brackets_its_computed_side() -> None:
    intent = Intent.model_validate(
        {
            "intent_type": "summary",
            "entity": "work_order_parts",
            "metrics": [
                {
                    "agg": "sum",
                    "field": {
                        "op": "multiply",
                        "left": {"op": "add", "left": "a", "right": "b"},
                        "right": "quantity",
                    },
                }
            ],
        }
    )
    assert describe_intent(intent) == "Sum of (a plus b) times quantity on work_order_parts"
