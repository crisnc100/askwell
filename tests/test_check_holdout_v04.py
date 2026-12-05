from __future__ import annotations

from pathlib import Path

import pytest

from askwell.gold import GoldItem, GoldReading, load_gold
from scripts import check_holdout as holdout
from tests.test_check_holdout import item

ROW_SERIES = (
    "WITH RECURSIVE series(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM series WHERE n < 1001) "
    "SELECT n FROM series"
)


def ambiguous(*queries: tuple[str, bool]) -> GoldItem:
    return GoldItem(
        id="fixture-ambiguous",
        category="ambiguous",
        difficulty="medium",
        features=[],
        question="Which figures went into the total?",
        gold_sql=None,
        ordered=False,
        refusal_reason=None,
        readings=tuple(
            GoldReading(description=f"Reading {i}", gold_sql=query, ordered=ordered)
            for i, (query, ordered) in enumerate(queries)
        ),
    )


@pytest.fixture
def runner(tmp_path: Path) -> holdout.Runner:
    path = tmp_path / "holdout.sqlite"
    path.touch()
    return holdout.database_runner(f"sqlite:///{path}")


def test_all_readings_run_and_must_be_distinct(runner: holdout.Runner) -> None:
    good = ambiguous(("SELECT 1", False), ("SELECT 2", False), ("SELECT 3", False))
    assert holdout.check_items([good], runner, []) == []
    duplicate = ambiguous(
        ("SELECT 1 UNION ALL SELECT 2", False), ("SELECT 2 UNION ALL SELECT 1", False)
    )
    [problem] = holdout.check_items([duplicate], runner, [])
    assert problem.check == "distinct_readings"
    assert "readings 1 and 2" in problem.detail


def test_readings_run_twice_and_must_be_non_empty(runner: holdout.Runner) -> None:
    candidate = ambiguous(("SELECT 1", False), ("SELECT 2 WHERE 1 = 0", False), ("SELECT 3", False))
    calls = 0

    def nondeterministic(sql: str) -> tuple[list[str], list[tuple[object, ...]]]:
        nonlocal calls
        if sql == "SELECT 3":
            calls += 1
            return ["column"], [(calls,)]
        return runner(sql)

    problems = holdout.check_items([candidate], nondeterministic, [])
    assert [p.check for p in problems] == ["runs", "runs"]
    assert [p.detail for p in problems] == [
        "reading 2: returns no rows",
        "reading 3: two runs differ",
    ]


def test_an_ordered_reading_checks_the_tie_at_its_limit(runner: holdout.Runner) -> None:
    tied = ambiguous(
        ("SELECT 1", False),
        ("SELECT 2 AS n UNION ALL SELECT 2 ORDER BY n LIMIT 1", True),
    )
    [problem] = holdout.check_items([tied], runner, [])
    assert problem.check == "ties"
    assert "reading 2: the row after LIMIT 1 ties" in problem.detail


def test_unordered_answers_are_capped_in_both_categories(runner: holdout.Runner) -> None:
    edge = item("edge", ROW_SERIES + " LIMIT 1000")
    oversized = item("oversized", ROW_SERIES)
    mixed = ambiguous((ROW_SERIES + " ORDER BY n", True), (ROW_SERIES, False))
    problems = holdout.check_items([edge, oversized, mixed], runner, [])
    assert [(p.item_id, p.check) for p in problems] == [
        ("oversized", "row_cap"),
        ("fixture-ambiguous", "row_cap"),
    ]


def test_main_checks_another_filename_against_v03(
    tmp_path: Path,
    runner: holdout.Runner,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    v03 = holdout.ROOT / "evals" / "gold" / "holdout-v03.jsonl"
    old = load_gold(v03)[0]
    new = item("fixture", None, question=old.question)
    path = tmp_path / "any-name.jsonl"
    path.write_text(new.model_dump_json())
    monkeypatch.setattr(holdout, "database_runner", lambda _url: runner)
    assert holdout.main([str(path), "--counts", "0,1,0,0"]) == 1
    assert "fixture: overlap:" in capsys.readouterr().out
    assert v03 in holdout.SEEN
    assert holdout.DEFAULT_COUNTS["ambiguous"] == 10
