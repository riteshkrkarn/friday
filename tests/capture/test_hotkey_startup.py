"""Test voice capture lifecycle without listening to a real keyboard."""

from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app


def test_windows_hotkey_starts_and_stops_with_server(monkeypatch):
    import openjarvis.capture.hotkey_listener as hotkey_module
    import openjarvis.server.app as app_module

    runner = Mock()
    runner_class = Mock(return_value=runner)
    monkeypatch.setattr(app_module, "sys", SimpleNamespace(platform="win32"))
    original_find_spec = app_module.importlib.util.find_spec
    monkeypatch.setattr(
        app_module.importlib.util,
        "find_spec",
        lambda name, *a, **kw: object()
        if name in {"sounddevice", "faster_whisper"}
        else original_find_spec(name, *a, **kw),
    )
    monkeypatch.setattr(hotkey_module, "HotkeyCaptureRunner", runner_class)
    config = JarvisConfig()
    config.security.enabled = False
    config.traces.enabled = False
    config.analytics.enabled = False
    config.reminders.enabled = False
    engine = Mock()
    app = create_app(engine, "cloud-model", config=config)
    with TestClient(app) as client:
        assert client.get("/v1/capture/status").json()["active"] is True
        runner_class.assert_called_once_with(
            trigger_key="ctrl_r",
            preferred_backend="auto",
            engine=engine,
            model="cloud-model",
        )
        runner.start.assert_called_once()
    runner.stop.assert_called_once()


def test_missing_speech_dependencies_are_reported(monkeypatch):
    import openjarvis.server.app as app_module

    monkeypatch.setattr(app_module, "sys", SimpleNamespace(platform="win32"))
    original_find_spec = app_module.importlib.util.find_spec
    monkeypatch.setattr(
        app_module.importlib.util,
        "find_spec",
        lambda name, *a, **kw: None
        if name == "sounddevice"
        else original_find_spec(name, *a, **kw),
    )
    config = JarvisConfig()
    config.security.enabled = False
    config.traces.enabled = False
    config.analytics.enabled = False
    config.reminders.enabled = False
    app = create_app(Mock(), "test", config=config)
    with TestClient(app) as client:
        status = client.get("/v1/capture/status").json()
    assert status["active"] is False
    assert "speech" in status["reason"]
