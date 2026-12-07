"""Feature switches: each v0.3 feature that can turn a refusal into an answer can be
switched off, by name, with `ASKWELL_FEATURES_OFF` (comma-separated). Off, Askwell
behaves as it did before the feature: the registry is built, the prompt is written and
the validator refuses exactly as then. The deploy gate (ADR-008) uses them to ship a
release with a feature that measured badly left off.

Code takes the set of features that are on, never reads the environment itself.
"""

from __future__ import annotations

# link_roles: name one of two links between the same tables.
# inferred_links: more links from column names, checked against the data.
# numeric_text: a text column that holds only numbers is a number.
# computed: a value computed from two numeric fields (multiply, subtract, add).
# durations: days between two dates, or from a date to now.
# has: keep rows that have, or have no, related rows.
# vs_aggregate: compare a field with its own average, minimum or maximum.
# agree: fill the intent twice in parallel; answer when both agree, ask when rows differ.
# second_pass: after a first-pass refusal, ask once more with the full form.
# keep_zero: count or sum related rows per row, 0 when there are none (second pass).
# metric_math: add, subtract, multiply or divide two metrics (second pass).
# computed3: a computed value with one computed side, three fields (second pass).
# second_agree: the second pass fills twice and answers only when both give the same rows.
# share: each row's metric as a fraction of its total over a coarser group (second pass).
# rank_within: keep the first N rows of each group, in a given order (second pass).
FEATURES: frozenset[str] = frozenset(
    {
        "link_roles",
        "inferred_links",
        "numeric_text",
        "computed",
        "durations",
        "has",
        "vs_aggregate",
        "median",
        "two_step",
        "agree",
        "second_pass",
        "keep_zero",
        "metric_math",
        "computed3",
        "second_agree",
        "share",
        "rank_within",
        "grouped_stats",
        "per_group",
    }
)
Features = frozenset[str]
DEFAULT_OFF: Features = frozenset({"agree", "second_pass"})
DEFAULT: Features = FEATURES - DEFAULT_OFF
# The switches that change what `registry init` drafts. Every other switch changes only
# how a question is answered, never a registry.
REGISTRY_FEATURES: Features = frozenset({"inferred_links", "numeric_text"})
# The slots only the second pass fills.
SECOND_PASS_SLOTS: Features = frozenset(
    {"keep_zero", "metric_math", "computed3", "share", "rank_within", "grouped_stats", "per_group"}
)
# Every switch that changes what the second pass does.
SECOND_PASS_SWITCHES: Features = SECOND_PASS_SLOTS | {"second_agree"}
ALL: Features = FEATURES


def parse_off(text: str) -> Features:
    """The features named in `text`, which must all exist."""
    names = {part.strip() for part in text.split(",") if part.strip()}
    unknown = sorted(names - FEATURES)
    if unknown:
        raise ValueError(f"unknown features {unknown}; known: {sorted(FEATURES)}")
    return frozenset(names)
