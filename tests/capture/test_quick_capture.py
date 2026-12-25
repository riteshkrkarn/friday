"""Tests for Friday quick capture (STT fallback, extractor, hotkey, Telegram, API)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from friday.capture.hotkey_listener import DoubleTapDetector, HotkeyCaptureRunner
from friday.capture.quick_capture import (
    capture_audio,
    capture_text,
    extract_item_fields,
    transcribe_audio,
)
from friday.capture.telegram_fallback import (
    capture_message_key,
    handle_telegram_capture,
    register_telegram_capture_handler,
)
from friday.server import item_routes
from friday.tools.item_store import ItemStore


@pytest.fixture()
def store(tmp_path):
    s = ItemStore(str(tmp_path / "capture_items.db"))
    yield s
    s.close()


# ---------------------------------------------------------------------------
# STT: Whisper-first with Deepgram fallback
# ---------------------------------------------------------------------------


def test_transcribe_uses_whisper_when_fast():
    whisper = MagicMock()
    whisper.transcribe.return_value = SimpleNamespace(text="  finish demo tomorrow  ")
    deepgram = MagicMock()
    deepgram.health.return_value = True

    res = transcribe_audio(
        b"wav-bytes",
        latency_threshold_s=5.0,
        whisper_backend=whisper,
        deepgram_backend=deepgram,
    )
    assert res.backend_used == "faster-whisper"
    assert res.text == "finish demo tomorrow"
    deepgram.transcribe.assert_not_called()


def test_transcribe_falls_back_to_deepgram_when_whisper_slow_or_fails():
    whisper = MagicMock()
    whisper.transcribe.side_effect = RuntimeError("whisper unavailable")
    deepgram = MagicMock()
    deepgram.health.return_value = True
    deepgram.transcribe.return_value = SimpleNamespace(text="submit hackathon")

    res = transcribe_audio(
        b"wav-bytes",
        whisper_backend=whisper,
        deepgram_backend=deepgram,
    )
    assert res.backend_used == "deepgram"
    assert res.text == "submit hackathon"

    # Also falls back when Whisper exceeds latency threshold
    slow_whisper = MagicMock()
    slow_whisper.transcribe.return_value = SimpleNamespace(text="slow text")
    res_slow = transcribe_audio(
        b"wav-bytes",
        latency_threshold_s=-1.0,  # force threshold exceeded
        whisper_backend=slow_whisper,
        deepgram_backend=deepgram,
    )
    assert res_slow.backend_used == "deepgram"


# ---------------------------------------------------------------------------
# Extraction & ItemStore persistence
# ---------------------------------------------------------------------------


def test_extract_item_fields_llm_and_heuristic():
    fake_engine = MagicMock()
    fake_engine.generate.return_value = {
        "content": '```json\n{"title": "Global AI Hack", "item_type": "hackathon", "due_date": "2026-12-05", "notes": "team of 2"}\n```'
    }
    fields, used = extract_item_fields(
        "Remind me about Global AI Hack on Dec 5",
        engine=fake_engine,
        model="nvidia/nemotron-3-ultra-550b-a55b",
        today=date(2026, 11, 25),
    )
    assert used == "llm"
    assert fields["item_type"] == "hackathon"
    assert fields["due_date"] == "2026-12-05"

    # Heuristic fallback when no engine is passed
    h_fields, h_used = extract_item_fields(
        "Won 1st prize at college hackathon tomorrow",
        today=date(2026, 11, 25),
    )
    assert h_used == "heuristic"
    assert h_fields["item_type"] == "hackathon"
    assert h_fields["due_date"] == "2026-11-26"


def test_capture_audio_saves_item_in_store(store):
    whisper = MagicMock()
    whisper.transcribe.return_value = SimpleNamespace(
        text="Won best AI project award today"
    )
    res = capture_audio(
        b"wav-bytes",
        whisper_backend=whisper,
        store=store,
        today=date(2026, 11, 25),
    )
    assert res.item.item_type == "achievement"
    assert res.item.needs_update is True
    assert res.item.due_date == "2026-11-25"
    assert store.get_item(res.item.id) is not None


def test_voice_notification_failure_does_not_report_a_saved_capture_as_failed(store, monkeypatch):
    monkeypatch.setattr("friday.capture.hotkey_listener.record_until_silence", lambda: b"audio")
    monkeypatch.setattr(
        "friday.capture.hotkey_listener.capture_audio",
        lambda *args, **kwargs: capture_text("Save my task", store=store),
    )
    notified = MagicMock(side_effect=RuntimeError("notification failed"))
    on_error = MagicMock()
    runner = HotkeyCaptureRunner(store=store, on_captured=notified, on_error=on_error)
    result = runner._capture_once()
    assert result is not None
    assert store.get_item(result.item.id) is not None
    assert len(store.list_items()) == 1
    on_error.assert_not_called()


# ---------------------------------------------------------------------------
# Double-tap hotkey detector
# ---------------------------------------------------------------------------


def test_double_tap_detector_window_and_reset():
    now = [0.0]
    detector = DoubleTapDetector("ctrl_r", window_seconds=0.4, clock=lambda: now[0])

    assert detector.on_release("ctrl_r") is False  # first tap at t=0.0
    now[0] = 0.25
    assert detector.on_release("ctrl_r") is True  # second tap within 0.4s

    # Third tap starts a fresh cycle
    now[0] = 0.35
    assert detector.on_release("ctrl_r") is False

    # Other key resets pending tap
    now[0] = 0.45
    assert detector.on_release("a") is False
    now[0] = 0.50
    assert detector.on_release("ctrl_r") is False

    # Too slow (> 0.4s) does not trigger
    now[0] = 1.2
    assert detector.on_release("ctrl_r") is False


# ---------------------------------------------------------------------------
# Telegram fallback & /v1/items/capture route
# ---------------------------------------------------------------------------


def test_telegram_capture_and_handler(store):
    usage = handle_telegram_capture("/capture", store=store)
    assert "Usage:" in usage

    reply = handle_telegram_capture(
        "/capture Submit Friday project due 2026-12-10",
        store=store,
    )
    assert reply.startswith("Saved [project]:")
    assert "2026-12-10" in reply
    assert len(store.list_items(item_type="project")) == 1

    # Channel handler integration
    callbacks = []
    sent = []

    class FakeChannel:
        def on_message(self, cb):
            callbacks.append(cb)

        def send(self, chat_id, text, **kwargs):
            sent.append((chat_id, text))

    ch = FakeChannel()
    register_telegram_capture_handler(ch, store=store)
    callbacks[0](SimpleNamespace(conversation_id="12345", content="Fix login bug tomorrow"))
    assert len(sent) == 1
    assert sent[0][0] == "12345"
    assert sent[0][1].startswith("Saved [task]:")


def test_telegram_redelivery_deduplicates_only_the_same_chat_message(store):
    callbacks = []
    replies = []

    class FakeChannel:
        def on_message(self, callback):
            callbacks.append(callback)

        def send(self, destination, text, **kwargs):
            replies.append((destination, text))

    register_telegram_capture_handler(FakeChannel(), store=store)
    def deliver(chat, message):
        callbacks[0](SimpleNamespace(channel="telegram", conversation_id=chat,
                                     message_id=message, content="/capture Save my task"))
    deliver("chat-1", "message-1")
    deliver("chat-1", "message-1")
    deliver("chat-1", "message-2")
    deliver("chat-2", "message-1")
    assert len(store.list_items()) == 3
    assert len(replies) == 4
    assert replies[0][1].startswith("Saved [task]:")
    assert replies[1][1].startswith("Already saved [task]:")
    assert replies[2][1].startswith("Saved [task]:")


def test_capture_text_route(tmp_path, monkeypatch):
    db_file = str(tmp_path / "route_capture.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(db_file))

    app = FastAPI()
    app.include_router(item_routes.router)
    client = TestClient(app)

    resp = client.post(
        "/v1/items/capture",
        json={"text": "Build Friday project due 2026-12-01"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["item"]["item_type"] == "project"
    assert data["item"]["due_date"] == "2026-12-01"


def test_capture_route_uses_server_model_for_natural_language(tmp_path, monkeypatch):
    db_file = str(tmp_path / "route_model_capture.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(db_file))
    app = FastAPI()
    app.include_router(item_routes.router)
    app.state.model = "test-model"
    app.state.engine = MagicMock()
    app.state.engine.generate.return_value = {
        "content": '{"title":"Demo","item_type":"project",'
        '"due_date":"2026-12-15","notes":""}'
    }

    response = TestClient(app).post(
        "/v1/items/capture", json={"text": "Finish my demo by December 15"}
    )

    assert response.status_code == 201
    assert response.json()["extractor_used"] == "llm"
    assert response.json()["item"]["due_date"] == "2026-12-15"
    assert app.state.engine.generate.call_args.kwargs["model"] == "test-model"


def test_keyed_capture_reuses_original_response_and_rejects_changed_text(tmp_path, monkeypatch):
    db_file = str(tmp_path / "route_keyed_capture.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(db_file))
    app = FastAPI()
    app.include_router(item_routes.router)
    app.state.model = "test-model"
    app.state.engine = MagicMock()
    app.state.engine.generate.return_value = {
        "content": '{"title":"Demo","item_type":"task","due_date":null,"notes":""}'
    }
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "capture-1"}
        first = client.post("/v1/items/capture", json={"text": "Save my demo"}, headers=headers)
        retry = client.post("/v1/items/capture", json={"text": "Save my demo"}, headers=headers)
        changed = client.post("/v1/items/capture", json={"text": "Save another task"}, headers=headers)
        distinct = client.post("/v1/items/capture", json={"text": "Save my demo"}, headers={"Idempotency-Key": "capture-2"})
        assert first.status_code == retry.status_code == distinct.status_code == 201
        assert first.json() == retry.json()
        assert changed.status_code == 409
        assert distinct.json()["item"]["id"] != first.json()["item"]["id"]
        assert app.state.engine.generate.call_count == 2
        with ItemStore(db_file) as store:
            assert store.delete_item(first.json()["item"]["id"])
        deleted_retry = client.post("/v1/items/capture", json={"text": "Save my demo"}, headers=headers)
        assert deleted_retry.status_code == 410
        assert app.state.engine.generate.call_count == 2


def test_concurrent_keyed_captures_reuse_first_saved_extraction(tmp_path):
    path = str(tmp_path / "concurrent_capture.db")
    with ItemStore(path):
        pass
    barrier = threading.Barrier(2)
    count_lock = threading.Lock()
    call_count = 0
    engine = MagicMock()

    def generate(*args, **kwargs):
        nonlocal call_count
        with count_lock:
            call_count += 1
            number = call_count
        title = threading.current_thread().name
        barrier.wait(timeout=5)
        if number == 1:
            return {"content": "{}"}  # Force one contender to use the heuristic.
        return {"content": json.dumps({
            "title": title, "item_type": "task", "due_date": None, "notes": ""
        })}

    engine.generate.side_effect = generate
    def capture():
        with ItemStore(path) as store:
            return capture_text("Save the task", store=store, engine=engine,
                                model="test-model", idempotency_key="same-request")
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(lambda _: capture(), range(2)))
    assert first.item.id == second.item.id
    assert first.item.title == second.item.title
    assert first.extractor_used == second.extractor_used
    assert first.extractor_used in {"llm", "heuristic"}
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


def test_telegram_capture_is_routed_by_connected_system(tmp_path, monkeypatch, request):
    from friday.channels._stubs import ChannelMessage
    from friday.channels.telegram import TelegramChannel
    from friday.core.config import JarvisConfig
    from friday.core.events import EventBus
    from friday.system import JarvisSystem

    config = JarvisConfig()
    config.sessions.db_path = str(tmp_path / "sessions.db")
    engine = MagicMock()
    system = JarvisSystem(config, EventBus(), engine, "mock", "test-model")
    request.addfinalizer(system.close)
    system.ask = MagicMock()
    handler = MagicMock(return_value="Saved [task]: Submit demo")
    monkeypatch.setattr(
        "friday.capture.telegram_fallback.handle_telegram_capture", handler
    )
    channel = TelegramChannel(bot_token="test")
    channel.send = MagicMock(return_value=True)
    system.wire_channel(channel)

    channel._handlers[0](ChannelMessage(
        channel="telegram", sender="user", content="/capture Submit demo",
        conversation_id="chat-123", message_id="message-456",
    ))

    handler.assert_called_once_with(
        "/capture Submit demo", engine=engine, model="test-model",
        idempotency_key=capture_message_key("telegram", "chat-123", "message-456"),
    )
    system.ask.assert_not_called()
    channel.send.assert_called_once_with(
        "chat-123", "Saved [task]: Submit demo", conversation_id="message-456"
    )


def test_connected_telegram_capture_reuses_redelivered_message(
    tmp_path, monkeypatch, request
):
    from friday.channels._stubs import ChannelMessage
    from friday.channels.telegram import TelegramChannel
    from friday.core.config import JarvisConfig
    from friday.core.events import EventBus
    from friday.system import JarvisSystem

    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path / "home"))
    config = JarvisConfig()
    config.sessions.db_path = str(tmp_path / "sessions.db")
    engine = MagicMock()
    engine.generate.return_value = {
        "content": '{"title":"Demo","item_type":"task","due_date":null,"notes":""}'
    }
    system = JarvisSystem(config, EventBus(), engine, "mock", "test-model")
    request.addfinalizer(system.close)
    channel = TelegramChannel(bot_token="test")
    channel.send = MagicMock(return_value=True)
    system.wire_channel(channel)
    message = ChannelMessage(channel="telegram", sender="user", content="/capture Submit demo",
                             conversation_id="chat-123", message_id="message-456")
    channel._handlers[0](message)
    channel._handlers[0](message)
    with ItemStore(str(tmp_path / "home" / "items.db")) as store:
        assert len(store.list_items()) == 1
    assert engine.generate.call_count == 1
    assert channel.send.call_count == 2
