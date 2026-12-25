import json

import pytest

from friday.agents.task_confirmation import confirmation, task_request
from friday.core.types import ToolResult


def receipt(action="add"):
    item = dict(id="123456789abc", title="Book room", item_type="task", status="open")
    args = dict(action=action, title=item["title"])
    if action == "update":
        item["status"] = "done"
        args = dict(action=action, id=item["id"], status="done")
    return ToolResult(
        "item_store",
        json.dumps(item),
        metadata={"_verified_item_source": True, "arguments": args},
    )


@pytest.mark.parametrize("action", ["add", "update"])
def test_verified_single_write(action):
    request = (action, "Book room")
    result = receipt(action)
    assert "Book room" in confirmation(request, [result])
    assert confirmation(request, [result, result]) is None
    assert confirmation((action, "Other"), [result]) is None
    for flag in ("outcome_unknown", "recovered_receipt", "injection_flagged"):
        result.metadata[flag] = True
        assert confirmation(request, [result]) is None
        del result.metadata[flag]
    result.success = False
    assert confirmation(request, [result]) is None
    result.success = True
    result.metadata.pop("_verified_item_source")
    assert confirmation(request, [result]) is None


@pytest.mark.parametrize("action", ["add", "update"])
def test_invalid_or_mismatched_result(action):
    request = (action, "Book room")
    result = receipt(action)
    item = json.loads(result.content)
    for patch in (dict(id="bad"), dict(item_type="project"), dict(status="archived")):
        result.content = json.dumps({**item, **patch})
        assert confirmation(request, [result]) is None
    result.content = "{"
    assert confirmation(request, [result]) is None
    result = receipt(action)
    result.metadata["arguments"]["action"] = "delete"
    assert confirmation(request, [result]) is None


@pytest.mark.parametrize(
    "text",
    [
        'Add a task called "Book room" and email Jane.',
        'Do not add a task called "Book room".',
        'Add a task called "Book room" for tomorrow.',
        "Mark the task Book room done and call Sam.",
        "Mark the task Book room and Call Sam done.",
        "Mark it done.",
        "Delete the task Book room.",
    ],
)
def test_no_confirmation_for_unclear_requests(text):
    assert task_request(text) is None
