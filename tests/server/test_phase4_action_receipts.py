"""Confirmed action receipts are scoped, bounded and contain minimal data."""

import hashlib
import json

from openjarvis.core.types import ToolCall
from openjarvis.tools._stubs import ToolExecutor
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def test_confirmed_item_action_creates_private_scoped_receipt(tmp_path):
    path = str(tmp_path / "items.db")
    scope = hashlib.sha256(b"request-id").hexdigest()
    with ItemStore(path) as store:
        store.begin_chat_attempt(scope, "first")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor._request_id = "request-id"
    executor._request_scope = scope
    executor._request_attempt_id = "first"
    executor._request_fingerprint = "fingerprint"
    executor._request_journal_path = path
    executor.begin_session(["Create a task"])
    result = executor.execute(ToolCall("save", "item_store", json.dumps({
        "action": "add", "title": "Private task", "notes": "Private notes",
    })))
    assert result.success
    item_id = json.loads(result.content)["id"]
    with ItemStore(path) as store:
        assert store.get_prior_action_receipts(scope, "first", "fingerprint") == []
        store.begin_chat_attempt(scope, "second")
        assert store.get_prior_action_receipts(scope, "second", "fingerprint") == [("add", item_id, "open")]
        assert store.get_prior_action_receipts(scope, "second", "other") == []
        assert not store.save_chat_action_receipt(scope, "first", "fingerprint", "delete", item_id)
        row = store._conn.execute("SELECT * FROM chat_action_receipts").fetchone()
        assert "Private task" not in str(tuple(row))
        assert "Private notes" not in str(tuple(row))
        store._conn.execute("UPDATE chat_action_receipts SET expires_at = '2000-01-01'")
        store._conn.commit()
        assert store.get_prior_action_receipts(scope, "second", "fingerprint") == []
