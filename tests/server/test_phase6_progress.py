import json

from fastapi.testclient import TestClient

from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


def test_stream_has_distinct_steps_without_private_arguments(tmp_path):
    app, _ = friday(tmp_path / "items.db")
    with TestClient(app) as c:
        r = ask(c, "Capture: Private lab then preview reminders", True)
        assert r.headers["X-Accel-Buffering"] == "no"
        steps = []
        for frame in r.text.split("\n\n"):
            if frame.startswith("event: tool_"):
                event, data = frame.split("\ndata: ")
                assert "Private lab" not in data
                steps.append((event, json.loads(data)))
        assert len(steps) == 6
        assert [data["operation"] for _, data in steps[::2]] == [
            "add",
            "get",
            "reminder_preview",
        ]
        for i in range(0, 6, 2):
            assert steps[i][1]["id"] == steps[i + 1][1]["id"]
            assert steps[i + 1][1]["status"] == "success"
            assert "arguments" not in steps[i][1]
