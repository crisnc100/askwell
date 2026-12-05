"""Eval metrics with Wilson 95% intervals (the list in ADR-006)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product
from typing import Any, Literal

from askwell.gold import REFUSAL_CATEGORIES

Outcome = Literal["correct", "wrong", "refused", "error", "pending", "clarified"]
AmbiguousOutcome = Literal["asked_well", "answered_without_asking", "wrong", "refused"]
Z95 = 1.959963984540054


def wilson(successes: int, total: int) -> tuple[float, float] | None:
    """The Wilson score interval for successes/total at 95%, or None when total is 0."""
    if total == 0:
        return None
    p = successes / total
    denominator = 1 + Z95**2 / total
    centre = (p + Z95**2 / (2 * total)) / denominator
    half = Z95 * math.sqrt(p * (1 - p) / total + Z95**2 / (4 * total**2)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


@dataclass(frozen=True)
class Rate:
    numerator: int
    denominator: int

    @property
    def value(self) -> float | None:
        return self.numerator / self.denominator if self.denominator else None

    @property
    def interval(self) -> tuple[float, float] | None:
        return wilson(self.numerator, self.denominator)

    def to_dict(self) -> dict[str, Any]:
        return {
            "n": self.numerator,
            "of": self.denominator,
            "rate": self.value,
            "ci95": list(self.interval) if self.interval else None,
        }


@dataclass(frozen=True)
class ItemOutcome:
    """One item, one system, one trial. `category` is the gold category."""

    item_id: str
    category: str
    outcome: Outcome
    cost_usd: float
    latency_ms: float
    clarification_matches: Sequence[Sequence[int]] = ()
    reading_count: int = 0


def _ambiguous_outcome(item: ItemOutcome) -> AmbiguousOutcome:
    if item.outcome == "correct":
        return "answered_without_asking"
    if item.outcome == "wrong":
        return "wrong"
    if item.outcome == "clarified" and item.reading_count >= 2:
        # One-to-one: the comparator accepts extra columns, so a single wide offer can
        # match several readings and must not stand for all of them.
        candidates_by_reading = [
            [
                candidate
                for candidate, matches in enumerate(item.clarification_matches)
                if reading in matches
            ]
            for reading in range(item.reading_count)
        ]
        if any(
            len(set(candidates)) == item.reading_count
            for candidates in product(*candidates_by_reading)
        ):
            return "asked_well"
    return "refused"


def summarise_ambiguous(outcomes: Sequence[ItemOutcome]) -> dict[str, Any]:
    ambiguous = [
        _ambiguous_outcome(o)
        for o in outcomes
        if o.category == "ambiguous" and o.outcome != "pending"
    ]
    wrong = ambiguous.count("wrong")
    answered = ambiguous.count("answered_without_asking")
    return {
        "items": len(ambiguous),
        "asked_well": Rate(ambiguous.count("asked_well"), len(ambiguous)).to_dict(),
        "answered_without_asking": Rate(answered, len(ambiguous)).to_dict(),
        "wrong": Rate(wrong, len(ambiguous)).to_dict(),
        "refused": Rate(ambiguous.count("refused"), len(ambiguous)).to_dict(),
        "wrong_answer_rate_given_answered": Rate(wrong, answered + wrong).to_dict(),
    }


def summarise(outcomes: list[ItemOutcome]) -> dict[str, Any]:
    """Standard metrics over finished, non-ambiguous items.

    An in-schema clarification stays in the accuracy denominator, outside coverage
    and false refusals. Refusal recall requires a refusal. Only returned rows count
    as answered.
    """
    included = [o for o in outcomes if o.category != "ambiguous"]
    done = [o for o in included if o.outcome != "pending"]
    ins = [o for o in done if o.category == "in_schema"]
    refusal_items = [o for o in done if o.category in REFUSAL_CATEGORIES]
    attempted = [o for o in ins if o.outcome not in ("refused", "clarified")]
    correct = sum(o.outcome == "correct" for o in ins)
    answered = [o for o in done if o.outcome in ("correct", "wrong")]
    wrong_answered = sum(o.outcome == "wrong" for o in answered)
    latencies = [o.latency_ms for o in done]
    summary = {
        "items": len(done),
        "pending": len(included) - len(done),
        "coverage": Rate(len(attempted), len(ins)).to_dict(),
        "execution_accuracy": Rate(correct, len(ins)).to_dict(),
        "accuracy_given_attempted": Rate(correct, len(attempted)).to_dict(),
        "false_refusal_rate": Rate(sum(o.outcome == "refused" for o in ins), len(ins)).to_dict(),
        "wrong_answer_rate_given_answered": Rate(wrong_answered, len(answered)).to_dict(),
        "refusal_recall": Rate(
            sum(o.outcome == "refused" for o in refusal_items), len(refusal_items)
        ).to_dict(),
        "execution_error_rate": Rate(sum(o.outcome == "error" for o in done), len(done)).to_dict(),
        "mean_cost_usd": statistics.fmean(o.cost_usd for o in done) if done else None,
        "p50_latency_ms": statistics.median(latencies) if latencies else None,
    }
    clarified = sum(o.outcome == "clarified" for o in ins)
    # Older reports have neither new outcome data nor an ambiguous group.
    if any(o.outcome == "clarified" for o in done) or len(included) != len(outcomes):
        summary["asked_instead_of_answering_rate"] = Rate(clarified, len(ins)).to_dict()
    return summary


def _right_by_question(
    records: list[dict[str, Any]], planned: int, items: Sequence[str] = ()
) -> dict[str, bool]:
    """Each in-schema question, right when right in more than half of the trials its
    run planned. A trial that is missing or pending is not right, so an unfinished run
    never lowers the bar. `items` are the run's planned in-schema questions: one with no
    finished trial at all has no record, and still counts as not right."""
    correct: dict[str, int] = dict.fromkeys(items, 0)
    for record in records:
        if record["category"] == "in_schema":
            hit = record["outcome"] == "correct"
            correct[record["item_id"]] = correct.get(record["item_id"], 0) + hit
    return {item: 2 * n > planned for item, n in correct.items()}


def question_level(
    records: list[dict[str, Any]], planned: int, items: Sequence[str] = ()
) -> tuple[int, int]:
    """(questions right in most of their planned trials, distinct questions),
    in-schema only."""
    right = _right_by_question(records, planned, items)
    return sum(right.values()), len(right)


def mcnemar_exact(only_after: int, only_before: int) -> float:
    """Two-sided exact McNemar p-value: a binomial test on the discordant questions."""
    n = only_after + only_before
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(only_after, only_before) + 1))
    return min(1.0, 2 * tail / 2**n)
