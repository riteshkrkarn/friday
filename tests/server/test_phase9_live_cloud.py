"""Opt-in synthetic planning checks. No model fallback or personal data."""

import os
from datetime import date

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.engine.cloud import CloudEngine
from openjarvis.engine.nim import NIMEngine
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool
from tests.server.test_phase9_planning import BASELINE, history

pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1",
    reason="live planning tests consume provider quota",
)


@pytest.mark.parametrize(
    "previous,request_text,expected",
    # The other ten cases are verified offline with a zero-call assertion.
    [(text, "Plan my day", count) for text, count, local in BASELINE if not local]
    + [
        ("", "How should I structure my day? I can squeeze in two blocks.", 2),
        ("", "Could you organize my day around a single study block?", 1),
        ("", "I'm totally booked today. Could you plan my day?", 0),
    ],
)
def test_live_session_count(tmp_path, monkeypatch, previous, request_text, expected):
    messages = history(previous) if previous else []
    check_live_plan(tmp_path, monkeypatch, messages, request_text, expected)


def check_live_plan(
    tmp_path, monkeypatch, messages, request_text, expected, *, day=None
):
    day = day or date.today()
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-120b")
    if model.startswith("groq/"):
        assert os.getenv("GROQ_API_KEY"), "Set GROQ_API_KEY"
        engine = CloudEngine()
    else:
        assert model.startswith("nvidia/") and os.getenv(
            "NIM_API_KEY"
        ), "Set NIM_API_KEY"
        engine = NIMEngine(host="https://integrate.api.nvidia.com")
    calls = []
    generate = engine.generate

    def bounded(messages, **options):
        if calls or options.get("tools"):
            pytest.fail("Expected at most one tool-free interpretation")
        calls.append(True)
        return generate(messages, **options)

    monkeypatch.setattr(engine, "generate", bounded)
    path = str(tmp_path / "items.db")
    with ItemStore(path) as db:
        for task in ("Report", "Exam", "Slides"):
            db.add_item(task, "task", due_date=day.isoformat())
    cfg = JarvisConfig()
    cfg.capture.enabled = cfg.reminders.enabled = cfg.agent.context_from_memory = False
    cfg.server.planning_interpreter = True
    agent = NativeOpenHandsAgent(engine, model, tools=[ItemStoreTool(path)])
    messages = [*messages, {"role": "user", "content": request_text}]
    try:
        with TestClient(create_app(engine, model, agent=agent, config=cfg)) as client:
            result = (
                client.post(
                    "/v1/chat/completions", json={"model": model, "messages": messages}
                )
                .raise_for_status()
                .json()
            )
            content = result["choices"][0]["message"]["content"]
            assert "Suggested plan" in content
            assert len(calls) == 1
            assert content.count(f"- {day} ·") == expected
            assert len(client.get("/v1/items").json()["items"]) == 3
    finally:
        engine.close()
