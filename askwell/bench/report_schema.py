"""The shape of an eval report's JSON (`evals/reports/<run id>.json`), which the Results
page reads.

`evals/report.schema.json` is generated from these models and committed, so a reader can
see the contract without reading Python:

    uv run python -m askwell.bench.report_schema --write

A test fails if the committed file differs from the models, or if any committed report or
any freshly built report does not validate.
"""

from __future__ import annotations

import json
import sys
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from askwell.bench.items import ROOT

SCHEMA_FILE = ROOT / "evals" / "report.schema.json"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rate(_Strict):
    """`n` of `of`, as a share, with its Wilson 95% interval. Both are null when `of` is 0."""

    n: int = Field(ge=0)
    of: int = Field(ge=0)
    rate: float | None = Field(ge=0, le=1)
    ci95: tuple[float, float] | None


class Row(_Strict):
    """Every metric for one schema, system and model, pooled over trials."""

    schema_: str = Field(alias="schema")
    system: str
    model: str
    trials: int = Field(ge=1)
    items: int = Field(ge=0)
    pending: int = Field(ge=0)
    coverage: Rate
    execution_accuracy: Rate
    accuracy_given_attempted: Rate
    false_refusal_rate: Rate
    wrong_answer_rate_given_answered: Rate
    refusal_recall: Rate
    execution_error_rate: Rate
    mean_cost_usd: float | None
    p50_latency_ms: float | None
    gold: str | None = None  # absent in reports from before --gold
    asked_instead_of_answering_rate: Rate | None = None


class AmbiguousRow(_Strict):
    """Outcomes for ambiguous questions, pooled over trials."""

    schema_: str = Field(alias="schema")
    system: str
    model: str
    gold: str
    trials: int = Field(ge=1)
    items: int = Field(ge=0)
    asked_well: Rate
    answered_without_asking: Rate
    wrong: Rate
    refused: Rate
    wrong_answer_rate_given_answered: Rate


class FloorCheck(_Strict):
    metric: str
    rule: str
    rate: Rate
    met: bool


class Floor(_Strict):
    """One schema's acceptance floor from `evals/floors.yaml`, checked on Askwell."""

    schema_: str = Field(alias="schema")
    gold: str | None = None  # set only on an entry for a second gold file
    model: str | None
    met: bool
    checks: list[FloorCheck]
    status_note: str | None
    cause: str | None
    next: str | None


SecondPassReason = Literal[
    "model_refused", "fill_invalid", "fills_disagreed", "query_failed", "budget_stopped", "unknown"
]


class Miss(_Strict):
    """An Askwell item that was not answered correctly, with its triage tag."""

    schema_: str = Field(alias="schema")
    # Reports made before the CSV path's misses were listed carry no system: Askwell's.
    system: Literal["ledgerline", "askwell_csv"] = "ledgerline"
    gold: str | None = None
    item_id: str
    trial: int = Field(ge=1)
    model: str
    outcome: Literal["wrong", "refused", "error", "pending", "clarified"]
    issue_codes: list[str]
    refusal: str | None
    error: str | None
    tag: Literal[
        "grammar_gap", "misread", "validator_false_reject", "builder_bug", "gold_issue", "untriaged"
    ]
    note: str
    # Set only when a second pass ran and did not answer; `refusal` is then the first
    # pass's. "unknown" marks records made before the reason was recorded.
    second_pass_reason: SecondPassReason | None = None
    second_pass_fills: list[Literal["valid", "refused", "invalid", "stopped", "unknown"]] = Field(
        default_factory=list[Literal["valid", "refused", "invalid", "stopped", "unknown"]]
    )
    second_pass_issue_codes: list[str] = Field(default_factory=list[str])


class SecondPassRow(_Strict):
    """Asks that went to the second pass, and why those it did not answer were not."""

    schema_: str = Field(alias="schema")
    system: str
    model: str
    gold: str
    ran: int = Field(ge=0)
    answered: int = Field(ge=0)
    not_answered: dict[SecondPassReason, int]


class BaselineWin(_Strict):
    """An item a baseline got right and Askwell did not."""

    schema_: str = Field(alias="schema")
    model: str
    trial: int = Field(ge=1)
    gold: str | None = None
    item_id: str
    system: str


class QuestionLevel(_Strict):
    """Distinct in-schema questions right in more than half of their trials."""

    schema_: str = Field(alias="schema")
    system: str
    model: str
    gold: str | None = None
    right: Rate


class Report(_Strict):
    """One eval run. `simulation` is set when any model answer was simulated, and says by
    which model and for which target."""

    run_id: str
    gold_files: list[str] = Field(default_factory=list[str])
    simulation: str | None
    notes: list[str]
    trials: int = Field(ge=1)
    status: Literal["complete", "partial", "aborted at budget"]
    abort_reason: str | None
    deferred: dict[str, int]
    spent_usd: float = Field(ge=0)
    registry_hashes: dict[str, str]
    table: list[Row]
    ambiguous: list[AmbiguousRow] = Field(default_factory=list[AmbiguousRow])
    floors: list[Floor]
    misses: list[Miss]
    baseline_wins: list[BaselineWin]
    # askwell_csv only: per schema, each table whose file failed the upload check, with
    # the check's problem codes. Its questions were scored as refused.
    csv_load_failures: dict[str, dict[str, list[str]]] = Field(
        default_factory=dict[str, dict[str, list[str]]]
    )
    # Runs of more than one trial only (builds/v03/plan.md, "How results are reported").
    question_level: list[QuestionLevel] = Field(default_factory=list[QuestionLevel])
    # Runs with the second pass on only.
    second_pass: list[SecondPassRow] = Field(default_factory=list[SecondPassRow])


def json_schema() -> str:
    schema = Report.model_json_schema(by_alias=True)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    if "--write" in argv:
        SCHEMA_FILE.write_text(json_schema(), encoding="utf-8")
        print(f"wrote {SCHEMA_FILE}")
        return 0
    if SCHEMA_FILE.read_text(encoding="utf-8") != json_schema():
        print(f"{SCHEMA_FILE} is out of date; run with --write")
        return 1
    print(f"{SCHEMA_FILE} matches the models")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
