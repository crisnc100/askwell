"""The plain-words description of an intent covers a share of a group's total and the
top rows within each group, which a clarification shows as one of two readings."""

from __future__ import annotations

from askwell.core.intent import Intent
from askwell.pipeline.describe import describe_intent


def test_a_share_names_its_metric_and_the_group_of_its_total() -> None:
    intent = Intent.model_validate(
        {
            "intent_type": "grouped_summary",
            "entity": "work_orders",
            "group_by": [{"field": "customers.region"}, {"field": "customers.name"}],
            "metrics": [
                {"agg": "sum", "field": "labor_hours", "alias": "hours"},
                {"agg": "share", "of": "hours", "within": ["customers.region"], "alias": "part"},
                {"agg": "share", "of": "hours", "within": [], "as_percent": True},
            ],
        }
    )
    assert describe_intent(intent) == (
        "Hours (sum of labor_hours), part (share: hours ÷ its total within the same "
        "customers.region), share: hours ÷ the total of all rows (%) on work_orders, "
        "grouped by customers.region, customers.name"
    )


def test_a_ranking_within_groups_says_how_many_it_keeps_per_group_and_by_what() -> None:
    intent = Intent.model_validate(
        {
            "intent_type": "row_list",
            "entity": "work_orders",
            "select": ["technicians.full_name", "id", "completed_at"],
            "rank_within": {
                "within": ["technicians.full_name"],
                "order_by": [{"target": "completed_at", "direction": "desc"}],
                "limit": 1,
            },
            "limit": 20,
        }
    )
    assert describe_intent(intent) == (
        "List technicians.full_name, id, completed_at from work_orders, keeping the first 1 "
        "per technicians.full_name by completed_at (high to low), limit 20"
    )
