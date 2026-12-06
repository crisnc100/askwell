"""HTTP API for clarifications and recording picks in workspace and app ask_log."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select

from askwell.api import create_app
from askwell.config import Settings, get_settings
from askwell.core.audit import AuditLog, ask_log
from askwell.pipeline.service import AskService, SchemaConfig
from askwell.workspace.api import HEADER, WorkspaceApp
from askwell.workspace.store import WorkspaceStore
from tests.core.conftest import FIELDSERVICE_REGISTRY
from tests.workspace.fake_model import FakeModel, fake_service

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "web" / "public" / "sample"

DISAGREEING: tuple[dict[str, Any], dict[str, Any]] = (
    {
        "intent_type": "summary",
        "entity": "orders",
        "metrics": [{"agg": "count", "alias": "all_orders"}],
    },
    {
        "intent_type": "summary",
        "entity": "orders",
        "metrics": [{"agg": "count", "alias": "paid_orders"}],
        "filters": [{"field": "status", "op": "eq", "value": "paid"}],
    },
)


def _read_audit(path: Path) -> list[dict[str, Any]]:
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as conn:
            return [dict(r) for r in conn.execute(select(ask_log)).mappings()]
    finally:
        engine.dispose()


def test_workspace_clarification_and_pick_recorded_in_ask_log(tmp_path: Path) -> None:
    store = WorkspaceStore(tmp_path / "workspaces")
    settings = get_settings().model_copy(update={"features_on": "agree"})
    model = FakeModel({"How many active orders?": DISAGREEING})
    app = create_app(service=fake_service(settings, model), workspaces=WorkspaceApp(store))

    with TestClient(app) as client:
        ws_id = client.post("/api/workspaces", json={"time_zone": "UTC"}).json()["id"]
        headers = {HEADER: ws_id}
        for name in ("customers.csv", "orders.csv"):
            resp = client.put(
                "/api/workspace/files",
                headers={**headers, "X-File-Name": name},
                content=(SAMPLE_DIR / name).read_bytes(),
            )
            assert resp.status_code == 200
        assert client.post("/api/workspace/check", headers=headers).status_code == 200
        assert (
            client.post("/api/workspace/confirm", headers=headers, json={"fields": {}}).status_code
            == 200
        )

        ask_resp = client.post(
            "/api/workspace/ask", headers=headers, json={"question": "How many active orders?"}
        )
        assert ask_resp.status_code == 200
        data = ask_resp.json()
        assert data["refusal"] is None
        assert data["explanation"] is None
        assert data["clarification"]["prompt"] == "Which did you mean?"
        options = data["clarification"]["options"]
        assert len(options) == 2
        assert options[0]["rows"] != options[1]["rows"]

        calls_before_pick = len(model.calls)
        pick_resp = client.post(
            "/api/workspace/ask/pick",
            headers=headers,
            json={"trace_id": data["trace_id"], "choice": 1},
        )
        assert pick_resp.status_code == 200
        assert pick_resp.json() == {"ok": True, "trace_id": data["trace_id"], "choice": 1}
        assert len(model.calls) == calls_before_pick

        # Unknown trace or out-of-range choice returns 404.
        assert (
            client.post(
                "/api/workspace/ask/pick",
                headers=headers,
                json={"trace_id": "nope", "choice": 0},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/workspace/ask/pick",
                headers=headers,
                json={"trace_id": data["trace_id"], "choice": 4},
            ).status_code
            == 404
        )

    workspace = store.open(ws_id, touch=False)
    rows = _read_audit(workspace.audit_path)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "clarified"
    assert rows[0]["sql"] == options[1]["sql"]
    assert rows[0]["row_count"] == len(options[1]["rows"])
    assert json.loads(rows[0]["validation"])["picked"] == 1


def test_demo_ask_and_pick_records_in_app_ask_log(
    sqlite_fieldservice: Engine, tmp_path: Path
) -> None:
    audit_path = tmp_path / "app.sqlite"
    audit_engine = create_engine(f"sqlite:///{audit_path}")
    settings: Settings = get_settings().model_copy(update={"features_on": "agree"})
    schemas = {
        "fieldservice": SchemaConfig(
            id="fieldservice",
            title="Field service",
            registry_path=FIELDSERVICE_REGISTRY,
            db_url=str(sqlite_fieldservice.url),
        )
    }
    pair: tuple[dict[str, Any], dict[str, Any]] = (
        {
            "intent_type": "summary",
            "entity": "invoices",
            "metrics": [{"agg": "count"}],
            "filters": [{"field": "status", "op": "eq", "value": "unpaid"}],
        },
        {
            "intent_type": "summary",
            "entity": "invoices",
            "metrics": [{"agg": "count"}],
            "filters": [{"field": "status", "op": "eq", "value": "paid"}],
        },
    )
    model = FakeModel({"How many open invoices?": pair})
    service = AskService(
        settings,
        schemas,
        model,  # type: ignore[arg-type]
        AuditLog(audit_engine),
        model="test/fake",
    )
    app = create_app(
        service=service, workspaces=WorkspaceApp(WorkspaceStore(tmp_path / "workspaces"))
    )
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/ask", json={"schema_id": "fieldservice", "question": "How many open invoices?"}
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["clarification"]["prompt"] == "Which did you mean?"

            pick = client.post("/ask/pick", json={"trace_id": data["trace_id"], "choice": 0})
            assert pick.status_code == 200
            assert (
                client.post("/ask/pick", json={"trace_id": "missing", "choice": 0}).status_code
                == 404
            )
    finally:
        audit_engine.dispose()

    rows = _read_audit(audit_path)
    assert len(rows) == 1
    assert rows[0]["outcome"] == "clarified"
    assert json.loads(rows[0]["validation"])["picked"] == 0
