from typing import Any

import pytest
from fastapi.testclient import TestClient

from askwell.api import create_app
from askwell.config import get_settings
from askwell.workspace.api import WorkspaceApp
from askwell.workspace.store import WorkspaceStore
from tests.workspace.conftest import new_workspace, upload
from tests.workspace.fake_model import FakeModel, fake_service

VALUE_REASON = "The allowed status values are not listed."
MISSING_REASON = "The question needs a column that is missing from the data."
GENERIC_SHARE = "Tick 'Share these values' for the relevant column on the Confirm page."
HIDDEN = "Check whether a column this question needs is hidden on the Confirm page."
CHECK_FILES = "Check that your files contain the data this question needs."
UNSUPPORTED = "This kind of question isn't supported yet."


@pytest.mark.parametrize(
    ("csv", "entity", "reason", "edits", "suggestion"),
    [
        (
            "id,status\n1,hold\n",
            "orders",
            VALUE_REASON,
            {},
            "Tick 'Share these values' for status on the Confirm page.",
        ),
        ("id,status,region\n1,hold,west\n", "orders", VALUE_REASON, {}, GENERIC_SHARE),
        ("id,status\n1,hold\n", None, VALUE_REASON, {}, GENERIC_SHARE),
        ("id,status\n1,hold\n", "unknown_table", VALUE_REASON, {}, GENERIC_SHARE),
        (
            "id,status\n1,hold\n",
            "orders",
            VALUE_REASON,
            {"orders.status": {"share_values": True}},
            GENERIC_SHARE,
        ),
        (
            "id,status\n1,hold\n",
            "orders",
            VALUE_REASON,
            {"orders.status": {"hidden": True}},
            GENERIC_SHARE,
        ),
        (
            "id,status\n1,hold\n",
            "orders",
            MISSING_REASON,
            {"orders.status": {"hidden": True}},
            HIDDEN,
        ),
        (
            "id,status\n1,hold\n",
            None,
            MISSING_REASON,
            {"orders.id": {"hidden": True}, "orders.status": {"hidden": True}},
            HIDDEN,
        ),
        ("id,status\n1,hold\n", "orders", MISSING_REASON, {}, CHECK_FILES),
        (
            "id,status\n1,hold\n",
            "orders",
            "This needs the median.",
            {"orders.status": {"hidden": True}},
            UNSUPPORTED,
        ),
        ("id,status\n1,hold\n", "orders", "This needs a nested aggregation.", {}, UNSUPPORTED),
    ],
)
def test_workspace_refusal_suggests_a_next_step(
    store: WorkspaceStore,
    csv: str,
    entity: str | None,
    reason: str,
    edits: dict[str, Any],
    suggestion: str,
) -> None:
    model = FakeModel(
        {
            "Question": {
                "intent_type": "unanswerable",
                "entity": entity,
                "unanswerable_reason": reason,
            }
        }
    )
    app = create_app(service=fake_service(get_settings(), model), workspaces=WorkspaceApp(store))
    with TestClient(app) as client:
        headers = new_workspace(client)
        assert upload(client, headers, "orders.csv", csv.encode()) == 200
        assert client.post("/api/workspace/check", headers=headers).json()["state"] == "checked"
        confirmed = client.post("/api/workspace/confirm", headers=headers, json={"fields": edits})
        assert confirmed.json()["state"] == "confirmed"
        answer = client.post("/api/workspace/ask", headers=headers, json={"question": "Question"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["explanation"] == {
            "message": f"The model found no way to answer this from your data: {reason}",
            "suggestion": suggestion,
        }
