"""The report counts the second pass's non-answers by reason and shows each miss's reason
next to the first pass's refusal. A run made before the reason was recorded still builds,
and a run without the second pass reads as before."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from askwell.bench import report as report_module
from askwell.bench.report_schema import Report
from askwell.bench.run import RunResult

FIRST = "it needs customers with no sites"


def _record(item: str, outcome: str, detail: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "key": f"fieldservice|m|t1|ledgerline|{item}|interpret-v3|a|b",
        "schema_id": "fieldservice",
        "model": "m",
        "trial": 1,
        "system": "ledgerline",
        "item_id": item,
        "gold": None,
        "category": "in_schema",
        "difficulty": "easy",
        "outcome": outcome,
        "cost_usd": 0.0,
        "latency_ms": 1.0,
        "error": None,
        "sql": None,
        "detail": {"refusal": FIRST if outcome == "refused" else None, **detail},
        "provenance": None,
        **extra,
    }


def _why(reason: str, fills: list[str], codes: list[str] | None = None) -> dict[str, Any]:
    return {
        "second_pass": "refused",
        "second_pass_reason": reason,
        "second_pass_fills": fills,
        "second_pass_issue_codes": codes or [],
    }


@pytest.fixture(autouse=True)
def no_triage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(report_module, "TRIAGE_DIR", tmp_path)


def _report(records: list[dict[str, Any]]) -> dict[str, Any]:
    result = RunResult(run_id="r", records=records, systems=["ledgerline"], models=["m"])
    report = report_module.build(result)
    Report.model_validate(json.loads(json.dumps(report, default=str)))
    return report


def test_non_answers_are_counted_by_reason_and_shown_on_each_miss() -> None:
    report = _report(
        [
            _record("fs-1", "refused", _why("model_refused", ["refused", "refused"])),
            _record("fs-2", "refused", _why("model_refused", ["valid", "refused"])),
            _record("fs-3", "refused", _why("fill_invalid", ["invalid", "valid"], ["value_shape"])),
            _record("fs-4", "refused", _why("fills_disagreed", ["valid", "valid"])),
            _record(
                "fs-5",
                "error",
                {"second_pass": "failed", "second_pass_reason": "query_failed"},
                error="the query failed",
            ),
            _record("fs-6", "correct", {"second_pass": "answered"}),
            _record("fs-7", "correct", {}),
        ]
    )
    [row] = report["second_pass"]
    assert row["ran"] == 6
    assert row["answered"] == 1
    assert row["not_answered"] == {
        "fill_invalid": 1,
        "fills_disagreed": 1,
        "model_refused": 2,
        "query_failed": 1,
    }
    by_item = {m["item_id"]: m for m in report["misses"]}
    assert by_item["fs-3"]["refusal"] == FIRST
    assert by_item["fs-3"]["second_pass_reason"] == "fill_invalid"
    assert by_item["fs-3"]["second_pass_issue_codes"] == ["value_shape"]

    text = report_module.render_markdown(report)
    assert "## Second pass: why it did not answer" in text
    assert (
        "| 6 | 1 | the model refused: 2, a fill was invalid: 1, "
        "the two fills disagreed: 1, the query failed: 1 |"
    ) in text
    assert (
        f"`fs-1` (fieldservice, fieldservice.jsonl, trial 1): refused — first pass: {FIRST}; "
        "second pass: the model refused (fills: refused, refused)."
    ) in text
    assert (
        f"first pass: {FIRST}; second pass: a fill was invalid "
        "(fills: invalid, valid; codes: value_shape)."
    ) in text
    assert "error — the query failed (second pass)." in text


def test_a_run_from_before_the_reason_still_builds() -> None:
    report = _report(
        [
            _record("fs-1", "refused", {"second_pass": "refused"}),
            _record("fs-2", "error", {"second_pass": "failed"}, error="the query failed"),
        ]
    )
    [row] = report["second_pass"]
    assert row["not_answered"] == {"query_failed": 1, "unknown": 1}
    by_item = {m["item_id"]: m for m in report["misses"]}
    assert by_item["fs-1"]["second_pass_reason"] == "unknown"
    assert by_item["fs-1"]["second_pass_fills"] == []
    text = report_module.render_markdown(report)
    assert f"first pass: {FIRST}; second pass: not recorded." in text


def test_without_the_second_pass_the_report_has_no_trace_of_it() -> None:
    report = _report([_record("fs-1", "refused", {})])
    assert "second_pass" not in report
    [miss] = report["misses"]
    assert not any(key.startswith("second_pass") for key in miss)
    text = report_module.render_markdown(report)
    assert "Second pass" not in text
    assert "first pass" not in text
