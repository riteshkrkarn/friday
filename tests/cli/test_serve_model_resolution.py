# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Tests for API server model selection."""

from __future__ import annotations

from openjarvis.cli.serve import _resolve_server_model


def test_startup_uses_explicit_fallback_when_default_is_unavailable(monkeypatch):
    import importlib

    from openjarvis.core.config import IntelligenceFallbackConfig, JarvisConfig

    module = importlib.import_module("openjarvis.cli.serve")
    config = JarvisConfig()
    config.intelligence.default_model = "primary"
    config.intelligence.fallbacks = [
        IntelligenceFallbackConfig(model="primary", engine="nim"),
        IntelligenceFallbackConfig(model="groq/model", engine="cloud"),
    ]
    calls = []

    def fake_get_engine(config, engine_key, model=None):
        calls.append((engine_key, model))
        return ("cloud", object()) if model == "groq/model" else None

    monkeypatch.setattr(module, "get_engine", fake_get_engine)
    resolved, selected = module._resolve_startup_engine(config, None, None)
    assert resolved[0] == "cloud"
    assert selected == "groq/model"
    assert calls == [(None, "primary"), ("cloud", "groq/model")]
    calls.clear()
    assert module._resolve_startup_engine(config, "nim", None) == (None, None)
    assert calls == [("nim", "primary")]


def test_startup_honors_legacy_fallback_model(monkeypatch):
    import importlib

    from openjarvis.core.config import JarvisConfig

    module = importlib.import_module("openjarvis.cli.serve")
    config = JarvisConfig()
    config.intelligence.default_model = "primary"
    config.intelligence.fallback_model = "groq/model"
    monkeypatch.setattr(
        module,
        "get_engine",
        lambda config, engine_key, model=None: ("cloud", object())
        if model == "groq/model"
        else None,
    )
    resolved, model = module._resolve_startup_engine(config, None, None)
    assert resolved[0] == "cloud"
    assert model == "groq/model"
from openjarvis.core.config import JarvisConfig


class _FakeEngine:
    def __init__(self, models: list[str]) -> None:
        self._models = models

    def list_models(self) -> list[str]:
        return self._models


def test_server_model_falls_back_to_reachable_ollama_model() -> None:
    cfg = JarvisConfig()
    cfg.server.model = "mlx-community/Qwen2.5-7B-Instruct-4bit"
    cfg.intelligence.default_model = "mlx-community/Qwen2.5-7B-Instruct-4bit"
    cfg.intelligence.fallback_model = "qwen3.5:9b"

    model = _resolve_server_model(
        None,
        config=cfg,
        engine_name="multi",
        engine=_FakeEngine(["qwen3.5:9b"]),
        all_models={"multi": ["qwen3.5:9b"]},
    )

    assert model == "qwen3.5:9b"


def test_server_model_prefers_reachable_configured_model() -> None:
    cfg = JarvisConfig()
    cfg.server.model = "mlx-community/Qwen2.5-7B-Instruct-4bit"
    cfg.intelligence.default_model = "qwen3.5:9b"
    cfg.intelligence.fallback_model = "qwen3.5:9b"

    model = _resolve_server_model(
        None,
        config=cfg,
        engine_name="multi",
        engine=_FakeEngine(["mlx-community/Qwen2.5-7B-Instruct-4bit", "qwen3.5:9b"]),
        all_models={"multi": ["mlx-community/Qwen2.5-7B-Instruct-4bit"]},
    )

    assert model == "mlx-community/Qwen2.5-7B-Instruct-4bit"


def test_server_model_keeps_explicit_cli_model() -> None:
    cfg = JarvisConfig()
    cfg.server.model = "configured-model"
    cfg.intelligence.fallback_model = "fallback-model"

    model = _resolve_server_model(
        "explicit-model",
        config=cfg,
        engine_name="multi",
        engine=_FakeEngine(["fallback-model"]),
        all_models={"multi": ["fallback-model"]},
    )

    assert model == "explicit-model"
