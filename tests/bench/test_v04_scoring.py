from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine

from askwell.bench import report, run
from askwell.bench.paired import load_run, wrong_given_answered
from askwell.bench.report_schema import Report
from askwell.bench.systems import AskwellSystem, SystemAnswer
from askwell.config import get_settings
from askwell.gold import GoldItem, GoldReading
from scripts import check_replay_report


def gold_item(item_id: str, category: str, **fields: object) -> GoldItem:
    return GoldItem.model_validate(
        {
            "id": item_id,
            "category": category,
            "difficulty": "easy",
            "features": [],
            "question": f"Question {item_id}?",
            "gold_sql": None,
            "ordered": False,
            "refusal_reason": None,
            **fields,
        }
    )


READINGS = (
    GoldReading(description="Count every order", gold_sql="SELECT 1", ordered=False),
    GoldReading(description="Count completed orders", gold_sql="SELECT 2", ordered=False),
)


@pytest.mark.parametrize(
    "fields",
    [
        {"readings": READINGS[:1]},
        {"readings": READINGS * 2},
        {"gold_sql": "SELECT 1"},
        {"ordered": True},
        {"refusal_reason": "Unknown"},
        {"readings": [{"description": "Two\nlines", "gold_sql": "SELECT 1", "ordered": False}] * 2},
        {"readings": [{"description": "Ordered", "gold_sql": "SELECT 1", "ordered": True}] * 2},
    ],
)
def test_ambiguous_gold_validates_its_shape(fields: dict[str, object]) -> None:
    with pytest.raises(
        ValueError, match=r"ambiguous items have|ambiguous items need|readings need"
    ):
        gold_item("a", "ambiguous", **{"readings": READINGS, **fields})


def test_regular_gold_cannot_have_readings() -> None:
    with pytest.raises(ValueError, match="only ambiguous items"):
        gold_item("a", "in_schema", gold_sql="SELECT 1", readings=READINGS)


def test_checkpoint_scores_clarifications_and_ambiguous_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg_ro: Engine
) -> None:
    third = GoldReading(description="Count open orders", gold_sql="SELECT 3", ordered=False)
    cases = {
        "asked-well": SystemAnswer([], False, None, 0, 1, clarification_rows=[[(1, 2)], [(1,)]]),
        "three-readings": SystemAnswer(
            [], False, None, 0, 1, clarification_rows=[[(1, 2)], [(1, 3)], [(3,)]]
        ),
        "one-candidate": SystemAnswer([], False, None, 0, 1, clarification_rows=[[(1, 2)]]),
        "missed-reading": SystemAnswer([], False, None, 0, 1, clarification_rows=[[(1,)], [(4,)]]),
        "valid-answer": SystemAnswer([(2,)], False, None, 0, 1),
        "wrong-answer": SystemAnswer([(4,)], False, None, 0, 1),
        "refused": SystemAnswer([], True, None, 0, 1),
        "execution-error": SystemAnswer([], False, "failed", 0, 1),
    }
    items = [
        gold_item(
            item_id,
            "ambiguous",
            readings=(*READINGS, third) if item_id == "three-readings" else READINGS,
        )
        for item_id in cases
    ]
    for item_id, category in [
        ("ordinary-clarification", "in_schema"),
        ("outside-clarification", "out_of_schema"),
        ("private-clarification", "should_refuse"),
        ("ordinary-refusal", "in_schema"),
        ("correct-refusal", "should_refuse"),
        ("ordinary-answer", "in_schema"),
    ]:
        fields = (
            {"gold_sql": "SELECT 1"} if category == "in_schema" else {"refusal_reason": "Decline"}
        )
        items.append(gold_item(item_id, category, **fields))
    cases["ordinary-clarification"] = cases["one-candidate"]
    cases["outside-clarification"] = cases["one-candidate"]
    cases["private-clarification"] = cases["one-candidate"]
    cases["ordinary-refusal"] = cases["refused"]
    cases["correct-refusal"] = cases["refused"]
    cases["ordinary-answer"] = SystemAnswer([(1,)], False, None, 0, 1)
    gold_path = tmp_path / "synthetic.jsonl"
    gold_path.write_text("\n".join(item.model_dump_json(exclude_unset=True) for item in items))
    monkeypatch.setattr(run, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(AskwellSystem, "answer", lambda self, item, _trial, _guard: cases[item.id])

    def evaluate() -> run.RunResult:
        return run.run_eval(
            get_settings(),
            run_id="test",
            schema_ids=["fieldservice"],
            systems=["ledgerline"],
            mode="replay",
            models=["fixture"],
            trials=2,
            budget_usd=0,
            gold=gold_path,
        )

    result = evaluate()
    assert evaluate().records == result.records
    assert load_run("test", tmp_path).records == result.records
    checkpoint = {r["item_id"]: r for r in result.records}
    assert checkpoint["one-candidate"]["outcome"] == "clarified"
    assert checkpoint["one-candidate"]["clarification_matches"] == [[0, 1]]
    assert checkpoint["asked-well"]["clarification_matches"] == [[0, 1], [0]]
    assert checkpoint["ordinary-clarification"]["clarification_matches"] == [[0]]
    assert checkpoint["private-clarification"]["clarification_matches"] == [[]]
    assert "clarification_matches" not in checkpoint["wrong-answer"]

    built = report.build(result)
    data = Report.model_validate(built)
    row = data.table[0]
    assert row.items == 12
    assert row.asked_instead_of_answering_rate is not None
    assert (row.asked_instead_of_answering_rate.n, row.asked_instead_of_answering_rate.of) == (2, 6)
    assert (row.coverage.n, row.coverage.of) == (2, 6)
    assert (row.execution_accuracy.n, row.execution_accuracy.of) == (2, 6)
    assert (row.accuracy_given_attempted.n, row.accuracy_given_attempted.of) == (2, 2)
    assert (row.false_refusal_rate.n, row.false_refusal_rate.of) == (2, 6)
    assert (row.wrong_answer_rate_given_answered.n, row.wrong_answer_rate_given_answered.of) == (
        0,
        2,
    )
    assert (row.refusal_recall.n, row.refusal_recall.of) == (2, 6)
    assert [r.right.of for r in data.question_level] == [3]
    paired = next(iter(wrong_given_answered(result).values()))
    assert paired["pooled"] == row.wrong_answer_rate_given_answered.model_dump(mode="json")
    ambiguity = data.ambiguous[0]
    assert ambiguity.items == 16
    assert ambiguity.asked_well.n == 4
    assert ambiguity.answered_without_asking.n == 2
    assert ambiguity.wrong.n == 2
    assert ambiguity.refused.n == 8
    assert (
        ambiguity.wrong_answer_rate_given_answered.n,
        ambiguity.wrong_answer_rate_given_answered.of,
    ) == (2, 4)
    assert {miss.item_id for miss in data.misses if miss.outcome == "clarified"} == {
        "ordinary-clarification",
        "outside-clarification",
        "private-clarification",
    }
    markdown = report.render_markdown(built)
    assert "## Ambiguous questions" in markdown
    assert "## Asked instead of answering" in markdown


def test_each_reading_uses_its_own_row_order(tmp_path: Path) -> None:
    ordered = GoldReading(
        description="Rank both rows",
        gold_sql="SELECT 1 AS n UNION ALL SELECT 2 ORDER BY n",
        ordered=True,
    )
    unordered = GoldReading(
        description="List two other rows",
        gold_sql="SELECT 3 UNION ALL SELECT 4",
        ordered=False,
    )
    path = tmp_path / "synthetic.jsonl"
    path.write_text(gold_item("a", "ambiguous", readings=(ordered, unordered)).model_dump_json())
    eval_item = run.items_for("fieldservice", path)[0]
    engine = create_engine("sqlite://")
    try:
        gold = run._Gold(engine, 1000, 1)
        assert run.score(eval_item, [(1,), (2,)], False, None, gold, 1000) == "correct"
        assert run.score(eval_item, [(2,), (1,)], False, None, gold, 1000) == "wrong"
        assert run.score(eval_item, [(4,), (3,)], False, None, gold, 1000) == "correct"
    finally:
        engine.dispose()


def test_ambiguous_gold_changes_invalidate_checkpoint_keys(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.jsonl"
    path.write_text(gold_item("a", "ambiguous", readings=READINGS).model_dump_json())
    item = run.items_for("fieldservice", path)[0]
    task = run.Task("fieldservice", "fixture", 1, "ledgerline", item)
    revised = replace(item, readings=(*item.readings, READINGS[0]))
    assert task.key != replace(task, item=revised).key


def test_legacy_replay_report_is_byte_identical(
    pg_seeded: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run, "RUNS_DIR", run.RUNS_DIR)
    markdown, data = check_replay_report.render()
    assert markdown.encode() == check_replay_report.COMMITTED.read_bytes()
    assert "ambiguous" not in data
