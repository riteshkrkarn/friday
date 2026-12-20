from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.memory.capture import capture_turn
from openjarvis.memory.personal import PersonalMemory, Scope
from openjarvis.memory.service import build_memory_service
from openjarvis.server.app import create_app
from openjarvis.tools.item_tools import ItemStoreTool


def personal_app(path):
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = (
        config.agent.context_from_memory
    ) = False
    config.memory.personal_enabled = True
    config.memory.personal_path = str(path / "personal.db")
    config.memory.facts_path = str(path / "facts.jsonl")
    config.memory.enabled = True
    engine = MagicMock(engine_id="mock")
    engine.generate.return_value = {"content": "I prefer a fake answer.", "usage": {}}
    assert build_memory_service(config, engine, "example") is None
    agent = NativeOpenHandsAgent(
        engine, "test", tools=[ItemStoreTool(str(path / "items.db"))]
    )
    return create_app(engine, "test", agent=agent, config=config), engine


@pytest.mark.parametrize("stream", [True, False])
def test_capture_is_opt_in_and_scoped(tmp_path, stream):
    app, engine = personal_app(tmp_path)
    memory = app.state.personal_memory
    with TestClient(app) as client:

        def send(text, **extra):
            result = client.post(
                "/v1/chat/completions",
                json={
                    "model": "test",
                    "stream": stream,
                    "project_id": "college",
                    "conversation_id": "c",
                    "messages": [{"role": "user", "content": text}],
                    **extra,
                },
            )
            assert result.status_code == 200

        send("Remember that I work at Example")
        memory.configure(capture=True)
        send("I prefer morning lectures", use_personal_memory=False)
        send("Do not remember this. I met Grace.")
        send("I will submit the paper. We decided to use SQLite.")
        send("I will submit the paper. We decided to use SQLite.")
        send("Remember that I prefer afternoon lectures", request_id="abc")
    with memory.connect() as db:
        rows = db.execute("SELECT * FROM memories ORDER BY rowid").fetchall()
    assert [(r["kind"], r["confirmed"]) for r in rows] == [
        ("commitment", 0),
        ("decision", 0),
        ("preference", 1),
    ]
    assert not memory.get(rows[0]["id"])
    assert memory.get(rows[-1]["id"], Scope("local", "college"))["sources"] == [
        {"source": "chat:abc", "conversation": "c"}
    ]
    assert engine.generate.call_count == 6


def test_disabled_or_unsafe_jobs_cannot_store(tmp_path):
    m = PersonalMemory(tmp_path / "db")
    m.configure(capture=True)
    for text in (
        "Remember my password is cat",
        "I work for whom?",
        "Example: I prefer dogs",
    ):
        capture_turn(m, m.scope, text)
    m.configure(capture=False)
    capture_turn(m, m.scope, "Remember I prefer dogs")
    with m.connect() as db:
        assert not db.execute("SELECT id FROM memories").fetchall()


@pytest.mark.parametrize(
    "bad_line",
    [
        "broken",
        "null",
        "{}",
        '{"text":"x","source":4}',
        '{"text":"x","created_at":"nan"}',
    ],
)
def test_bad_legacy_file_allows_startup_and_repair(tmp_path, bad_line, caplog):
    path = tmp_path / "facts.jsonl"
    valid = '{"text":"personal detail","trust":"trusted"}'
    path.write_text(valid + "\n" + bad_line)
    app, _ = personal_app(tmp_path)
    assert "Legacy facts import skipped" in caplog.text
    assert "personal detail" not in caplog.text
    with app.state.personal_memory.connect() as db:
        assert not db.execute("SELECT id FROM memories").fetchall()
    path.write_text(valid)
    restarted, _ = personal_app(tmp_path)
    with restarted.state.personal_memory.connect() as db:
        records = db.execute("SELECT text FROM memories").fetchall()
    assert [r["text"] for r in records] == ["personal detail"]
