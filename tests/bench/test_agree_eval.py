"""Eval path with `agree` on: records `clarified` with `clarification_rows`, counts both
fills in cost, and distinguishes fill keys across export/import/replay."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import Engine

from askwell.bench import report as report_module
from askwell.bench import run as run_module
from askwell.config import get_settings
from askwell.llm.replay import ReplayStore
from askwell.llm.simulate import answer_path, import_answers, pending_requests

UNPAID = {
    "intent_type": "summary",
    "entity": "invoices",
    "metrics": [{"agg": "count"}],
    "filters": [{"field": "status", "op": "eq", "value": "unpaid"}],
}

PAID = {
    "intent_type": "summary",
    "entity": "invoices",
    "metrics": [{"agg": "count"}],
    "filters": [{"field": "status", "op": "eq", "value": "paid"}],
}


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(run_module, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(run_module, "EVAL_RECORDINGS", tmp_path / "recordings")
    monkeypatch.setattr(run_module, "EVAL_PENDING", tmp_path / "pending")
    monkeypatch.setattr(report_module, "TRIAGE_DIR", tmp_path / "triage")
    return tmp_path


def test_eval_agree_records_clarified_with_rows_and_counts_both_fills(
    isolated: Path, pg_seeded: Engine
) -> None:
    gold_file = isolated / "mini.jsonl"
    items = [
        {
            "id": "in-001",
            "category": "in_schema",
            "difficulty": "easy",
            "features": ["filter"],
            "question": "How many invoices are unpaid?",
            "gold_sql": "SELECT count(*) FROM invoices WHERE status = 'unpaid'",
            "ordered": False,
            "refusal_reason": None,
        },
        {
            "id": "amb-001",
            "category": "ambiguous",
            "difficulty": "medium",
            "features": ["filter"],
            "question": "How many active invoices?",
            "gold_sql": None,
            "ordered": False,
            "refusal_reason": None,
            "readings": [
                {
                    "description": "Unpaid invoices",
                    "gold_sql": "SELECT count(*) FROM invoices WHERE status = 'unpaid'",
                    "ordered": False,
                },
                {
                    "description": "Paid invoices",
                    "gold_sql": "SELECT count(*) FROM invoices WHERE status = 'paid'",
                    "ordered": False,
                },
            ],
        },
    ]
    gold_file.write_text("\n".join(json.dumps(i) for i in items) + "\n", encoding="utf-8")

    agree_settings = get_settings().model_copy(update={"features_on": "agree"})
    exported = run_module.run_eval(
        agree_settings,
        run_id="agree-eval",
        schema_ids=["fieldservice"],
        systems=["ledgerline"],
        mode="export",
        models=["target/model"],
        trials=1,
        budget_usd=1.0,
        gold=gold_file,
    )
    assert exported.records == []
    assert exported.deferred == {"fieldservice/ledgerline": 2}

    pending_dir = isolated / "pending" / "fieldservice" / "ledgerline"
    pending_files = pending_requests(pending_dir)
    # 2 items x 2 fills = 4 distinct pending requests with distinct replay keys.
    assert len(pending_files) == 4
    keys = set()
    for req_file in pending_files:
        req = json.loads(req_file.read_text(encoding="utf-8"))
        keys.add(req["key"])
        fill = req["context"]["fill"]
        item_id = req["context"]["item_id"]
        if item_id == "in-001":
            # Both fills disagree on an in_schema question -> clarified.
            body = UNPAID if fill == 1 else PAID
        else:
            # Fill 1 matches reading 0 (unpaid), fill 2 matches reading 1 (paid) -> asked_well.
            body = UNPAID if fill == 1 else PAID
        answer_path(pending_dir, req["key"]).write_text(
            json.dumps({"key": req["key"], "simulated_by": "fixture", "response": body}),
            encoding="utf-8",
        )
    assert len(keys) == 4

    store_path = isolated / "recordings" / "fieldservice" / "ledgerline.jsonl"
    store = ReplayStore(store_path)
    assert len(import_answers(pending_dir, store)) == 4
    # Give each fill a non-zero recorded cost to verify cost sums both fills.
    reloaded_lines = []
    for line in store_path.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        entry["record"]["cost_usd"] = 0.0025
        reloaded_lines.append(json.dumps(entry))
    store_path.write_text("\n".join(reloaded_lines) + "\n", encoding="utf-8")

    result = run_module.run_eval(
        agree_settings,
        run_id="agree-eval",
        schema_ids=["fieldservice"],
        systems=["ledgerline"],
        mode="replay",
        models=["target/model"],
        trials=1,
        budget_usd=1.0,
        gold=gold_file,
    )
    assert len(result.records) == 2
    by_id = {r["item_id"]: r for r in result.records}

    in_rec = by_id["in-001"]
    assert in_rec["outcome"] == "clarified"
    assert in_rec["clarification_matches"] == [[0], []]
    assert in_rec["cost_usd"] == pytest.approx(0.005)
    assert "|agree=1" in in_rec["key"]

    amb_rec = by_id["amb-001"]
    assert amb_rec["outcome"] == "clarified"
    assert amb_rec["clarification_matches"] == [[0], [1]]
    assert amb_rec["reading_count"] == 2
    assert amb_rec["cost_usd"] == pytest.approx(0.005)

    report = report_module.build(result)
    assert report["table"][0]["asked_instead_of_answering_rate"]["n"] == 1
    assert report["table"][0]["asked_instead_of_answering_rate"]["of"] == 1
    assert report["table"][0]["mean_cost_usd"] == pytest.approx(0.005)
    assert report["ambiguous"][0]["asked_well"]["n"] == 1
    assert report["ambiguous"][0]["asked_well"]["of"] == 1
