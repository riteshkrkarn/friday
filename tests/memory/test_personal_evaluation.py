from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.engine._base import EngineConnectionError
from openjarvis.engine.multi import MultiEngine
from openjarvis.memory.evaluate import evaluate
from openjarvis.server.app import create_app
from openjarvis.tools.item_tools import ItemStoreTool
from tests.memory.test_personal_capture import personal_app


@pytest.mark.parametrize("days", [14, 182, 365])
def test_retrieval_and_answer_quality(days):
    report = evaluate(days)
    print(report)
    assert report["leaks"] == report["stale"] == 0
    assert report["abstentions"] == report["unknowns"]
    assert report["hit_at_5"] >= report["baseline_hit_at_5"]
    assert report["answer_accuracy"] == report["hit_at_5"] == 1
    assert report["max_estimated_evidence_tokens"] <= 512
    assert report["simulated_embedding_calls"] > 0 and report["outage_recovered"]


def test_model_switch_preserves_consent_and_evidence(tmp_path):
    app, _ = personal_app(tmp_path)
    m = app.state.personal_memory
    m.configure(recall=True, cloud=True)
    m.save("Campus project Aurora", shared=True)
    m.save("Campus project HIDDEN")
    first, second = MagicMock(), MagicMock()
    first.list_models.return_value = ["one"]
    second.list_models.return_value = ["two"]
    first.generate.side_effect = EngineConnectionError("offline")
    second.generate.return_value = {"content": "Draft for Aurora", "usage": {}}
    router = MultiEngine(
        [("a", first), ("b", second)], fallbacks=[("one", "a"), ("two", "b")]
    )
    agent = NativeOpenHandsAgent(
        router, "one", tools=[ItemStoreTool(str(tmp_path / "items.db"))]
    )
    replacement = create_app(router, "one", agent=agent, config=app.state.config)
    with TestClient(replacement) as client:
        r = client.post(
            "/v1/chat/completions",
            json={
                "model": "one",
                "messages": [
                    {"role": "user", "content": "Suggest a campus project outline"}
                ],
            },
        )
        assert r.status_code == 200 and r.json()["model"] == "two"
    for provider in (first, second):
        provider.generate.assert_called_once()
        sent = "\n".join(
            message.text for message in provider.generate.call_args.args[0]
        )
        assert "Aurora" in sent and "HIDDEN" not in sent
